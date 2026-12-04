<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '@/api/http'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const username = ref('')
const password = ref('')
const error = ref<string | null>(null)
const busy = ref(false)
const userInput = ref<HTMLInputElement | null>(null)
const passwordInput = ref<HTMLInputElement | null>(null)

onMounted(() => userInput.value?.focus())

/** 只接受站内绝对路径，挡掉 //evil.com 这类跳转 */
function safeRedirect(): string {
  const raw = route.query.redirect
  const target = typeof raw === 'string' ? raw : '/'
  return target.startsWith('/') && !target.startsWith('//') ? target : '/'
}

async function submit() {
  if (busy.value) return
  error.value = null

  if (!username.value.trim() || !password.value) {
    error.value = '请输入用户名和密码'
    return
  }

  busy.value = true
  try {
    await auth.login(username.value.trim(), password.value)
    await router.replace(safeRedirect())
  } catch (err) {
    if (err instanceof ApiError) {
      // 401 密码错 / 429 锁了 / 503 没配凭证，后端 message 本身就是人话
      error.value = err.message
    } else {
      error.value = '无法连接后端服务，请确认服务已启动'
    }
    password.value = ''
    passwordInput.value?.focus()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="relative flex min-h-screen items-center justify-center px-4">
    <!-- 一点背景光，纯装饰 -->
    <div class="pointer-events-none absolute inset-0 overflow-hidden">
      <div
        class="absolute left-1/2 top-1/3 h-72 w-72 -translate-x-1/2 -translate-y-1/2 rounded-full bg-mint-400/10 blur-[110px]"
      />
    </div>

    <div class="relative w-full max-w-sm">
      <div class="mb-8 text-center">
        <p class="text-[11px] tracking-[0.28em] text-mist-400">DAILY SCHEDULER</p>
        <h1 class="mt-2 text-2xl font-semibold text-mist-50">待办事项</h1>
        <p class="mt-2 text-xs text-mist-400">登录后才能查看任务和设置</p>
      </div>

      <form
        class="rounded-2xl border border-ink-700/70 bg-ink-900/80 p-7 shadow-2xl shadow-black/40"
        @submit.prevent="submit"
      >
        <label class="block text-xs text-mist-400" for="username">用户名</label>
        <input
          id="username"
          ref="userInput"
          v-model="username"
          type="text"
          autocomplete="username"
          spellcheck="false"
          class="mt-2 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none transition placeholder:text-mist-400/40 focus:border-mint-400/60 focus:ring-2 focus:ring-mint-400/20"
        />

        <label class="mt-5 block text-xs text-mist-400" for="password">密码</label>
        <input
          id="password"
          ref="passwordInput"
          v-model="password"
          type="password"
          autocomplete="current-password"
          class="mt-2 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none transition placeholder:text-mist-400/40 focus:border-mint-400/60 focus:ring-2 focus:ring-mint-400/20"
        />

        <p
          v-if="error"
          class="mt-4 rounded-lg border border-rose-400/30 bg-rose-400/10 px-3 py-2 text-xs leading-relaxed text-rose-400"
        >
          {{ error }}
        </p>

        <button
          type="submit"
          :disabled="busy"
          class="mt-6 w-full rounded-lg bg-mint-400 px-4 py-2.5 text-sm font-medium text-ink-950 transition hover:bg-mint-300 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {{ busy ? '验证中…' : '登录' }}
        </button>
      </form>

      <p class="mt-6 text-center text-[11px] text-mist-400">账号由服务端 .env 配置</p>
    </div>
  </div>
</template>
