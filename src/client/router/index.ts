import { createRouter, createWebHistory } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      // layout: 'bare' → App.vue 不渲染侧栏，整页只有登录卡片
      meta: { public: true, layout: 'bare' },
    },
    {
      path: '/',
      name: 'today',
      component: () => import('@/views/TodayView.vue'),
    },
    {
      path: '/focus',
      name: 'focus',
      component: () => import('@/views/FocusRecordsView.vue'),
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('@/views/SettingsView.vue'),
    },
  ],
})

/**
 * 未登录一律去 /login，并记住原地址，登录后跳回去。
 *
 * 这只是体验层：真正的门禁在后端中间件——页面壳谁都能下到，
 * 但没有登录拿不到任何 /api 数据，前端绕过去也没用。
 */
router.beforeEach(async (to) => {
  const auth = useAuthStore()
  // 刷新页面时 store 是空的，先问一次后端再决定放行
  if (!auth.checked) await auth.check()

  if (to.meta.public) {
    return auth.authenticated ? { name: 'today' } : true
  }
  if (!auth.authenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  return true
})

export default router
