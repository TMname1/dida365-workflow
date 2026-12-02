<script setup lang="ts">
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { computed, ref, watch } from 'vue'

import { api } from '@/api'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

/** 登录页不套侧栏：meta.layout = 'bare' */
const isBare = computed(() => route.meta.layout === 'bare')

const online = ref<boolean | null>(null)
const tokenReady = ref(false)

async function loadHealth() {
  try {
    const health = await api.health()
    online.value = health.status === 'ok'
    tokenReady.value = health.token_ready
  } catch {
    // 未登录时 /api 全 401，这里走到 catch 属正常
    online.value = false
  }
}

// 登录页和未登录状态都不探活：那会儿任何 /api 调用都会 401
watch(
  () => auth.authenticated && !isBare.value,
  (active) => {
    if (active) loadHealth()
  },
  { immediate: true },
)

async function signOut() {
  await auth.logout()
  await router.replace({ name: 'login' })
}

const nav = [
  { to: '/', label: '待办', icon: '◐' },
  { to: '/focus', label: '时间记录', icon: '◷' },
  { to: '/settings', label: '设置', icon: '⚙' },
]
</script>

<template>
  <RouterView v-if="isBare" />

  <div v-else class="flex min-h-screen">
    <aside class="flex w-56 shrink-0 flex-col border-r border-ink-700/70 px-4 py-6">
      <div class="mb-8 px-2">
        <p class="text-[11px] tracking-[0.28em] text-mist-400">DAILY SCHEDULER</p>
        <h1 class="mt-1 text-lg font-semibold text-mist-50">待办事项</h1>
      </div>

      <nav class="flex flex-col gap-1">
        <RouterLink
          v-for="item in nav"
          :key="item.to"
          :to="item.to"
          class="flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-mist-200 transition hover:bg-ink-800"
          active-class="bg-ink-800 text-mist-50"
        >
          <span class="text-mist-400">{{ item.icon }}</span>
          {{ item.label }}
        </RouterLink>
      </nav>

      <div class="mt-auto space-y-2 px-2 text-[11px] text-mist-400">
        <p class="flex items-center gap-2">
          <span
            class="inline-block h-1.5 w-1.5 rounded-full"
            :class="online ? 'bg-mint-400' : 'bg-rose-400'"
          />
          后端 {{ online ? '已连接' : online === false ? '未连接' : '检测中' }}
        </p>
        <p class="flex items-center gap-2">
          <span
            class="inline-block h-1.5 w-1.5 rounded-full"
            :class="tokenReady ? 'bg-mint-400' : 'bg-flare-400'"
          />
          滴答 {{ tokenReady ? '已授权' : '未授权' }}
        </p>

        <div class="flex items-center justify-between gap-2 border-t border-ink-700/70 pt-3">
          <span class="truncate" :title="auth.username ?? '已登录'">
            {{ auth.username ?? '已登录' }}
          </span>
          <button
            type="button"
            class="shrink-0 rounded px-1.5 py-0.5 text-mist-400 transition hover:bg-ink-800 hover:text-mist-50"
            @click="signOut"
          >
            退出
          </button>
        </div>
      </div>
    </aside>

    <main class="min-w-0 flex-1">
      <RouterView />
    </main>
  </div>
</template>
