import { defineStore } from 'pinia'
import { ref } from 'vue'

import { api } from '@/api'

/**
 * 登录态。
 *
 * 唯一真相在后端 Cookie 里，这里只是缓存一份给路由守卫和页面用：
 * 刷新页面后 cookie 还在，check() 问一次 /api/me 就恢复了。
 */
export const useAuthStore = defineStore('auth', () => {
  const authenticated = ref(false)
  const username = ref<string | null>(null)
  /** 是否问过后端；false 表示"还不知道"，守卫要等 check() 完再决定 */
  const checked = ref(false)

  async function check(): Promise<void> {
    try {
      const me = await api.me()
      authenticated.value = me.authenticated
      username.value = me.username
    } catch {
      // 后端挂了也按未登录处理：至少先看到登录页，而不是白屏
      authenticated.value = false
      username.value = null
    } finally {
      checked.value = true
    }
  }

  /** 失败时抛 ApiError（401 密码错 / 429 锁了 / 503 没配），由页面决定怎么显示 */
  async function login(user: string, password: string): Promise<void> {
    const me = await api.login(user, password)
    authenticated.value = me.authenticated
    username.value = me.username
    checked.value = true
  }

  async function logout(): Promise<void> {
    try {
      await api.logout()
    } catch {
      // 会话早就失效也无所谓，本地状态照样清
    }
    reset()
  }

  /** 会话过期 / 主动退出时调用 */
  function reset(): void {
    authenticated.value = false
    username.value = null
    checked.value = true
  }

  return { authenticated, username, checked, check, login, logout, reset }
})
