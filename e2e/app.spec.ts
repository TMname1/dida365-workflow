import { expect, test } from '@playwright/test'

test('计划页可用（后端未启动时也不白屏）', async ({ page }) => {
  await page.goto('/')

  await expect(page.getByRole('heading', { name: '今日做什么' })).toBeVisible()
  await expect(page.getByRole('link', { name: '计划', exact: true })).toBeVisible()

  // 只有两个入口
  await expect(page.getByRole('link', { name: '设置' })).toBeVisible()
  await expect(page.getByText('任务与估时')).toHaveCount(0)

  await page.getByRole('link', { name: '设置' }).click()
  await expect(page.getByRole('heading', { name: '读哪些任务' })).toBeVisible()
  await expect(page.getByPlaceholder('6b0a6ceee4b0a18c74d63bba')).toBeVisible()
  await expect(page.getByPlaceholder('sched')).toBeVisible()
  await expect(page.getByText('读取全部清单（跨清单，跳过已归档）')).toBeVisible()
})
