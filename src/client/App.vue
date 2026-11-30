<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'
import { onMounted, ref } from 'vue'

import { api } from '@/api'

const online = ref<boolean | null>(null)
const tokenReady = ref(false)

onMounted(async () => {
  try {
    const health = await api.health()
    online.value = health.status === 'ok'
    tokenReady.value = health.token_ready
  } catch {
    online.value = false
  }
})

const nav = [
  { to: '/', label: '今日计划', icon: '◐' },
  { to: '/tasks', label: '任务与估时', icon: '≡' },
  { to: '/settings', label: '设置', icon: '⚙' },
]
</script>

<template>
  <div class="flex min-h-screen">
    <aside class="flex w-56 shrink-0 flex-col border-r border-ink-700/70 px-4 py-6">
      <div class="mb-8 px-2">
        <p class="text-[11px] tracking-[0.28em] text-mist-400">DAILY SCHEDULER</p>
        <h1 class="mt-1 text-lg font-semibold text-mist-50">今日做什么</h1>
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
      </div>
    </aside>

    <main class="min-w-0 flex-1">
      <RouterView />
    </main>
  </div>
</template>
