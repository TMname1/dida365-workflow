<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api } from '@/api'
import { shortDate } from '@/api/http'
import type { TaskRow } from '@/api/types'

type Scope = 'unestimated' | 'pool' | 'all'

const route = useRoute()
const router = useRouter()
const initial = String(route.query.scope ?? 'unestimated')
const scope = ref<Scope>(
  ['unestimated', 'pool', 'all'].includes(initial) ? (initial as Scope) : 'unestimated',
)

watch(scope, (value) => {
  router.replace({ query: { scope: value } })
})
const tasks = ref<TaskRow[]>([])
const loading = ref(false)
const message = ref<string | null>(null)

const tabs: { key: Scope; label: string }[] = [
  { key: 'unestimated', label: '待估时' },
  { key: 'pool', label: '参与排期' },
  { key: 'all', label: '全部' },
]

const chips = [0.5, 1, 2, 3, 4, 6, 8]

const empty = computed(() => !loading.value && tasks.value.length === 0)

async function load() {
  loading.value = true
  message.value = null
  try {
    tasks.value = await api.tasks(scope.value)
  } catch {
    message.value = '读取任务失败，确认后端已启动并完成同步'
  } finally {
    loading.value = false
  }
}

async function estimate(task: TaskRow, hours: number) {
  await api.setEstimate(task.id, hours)
  message.value = `「${task.title}」预计 ${hours}h 已保存`
  await load()
}

function priorityLabel(value: number) {
  return value >= 5 ? '高' : value >= 3 ? '中' : value > 0 ? '低' : ''
}

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-3xl px-8 py-8">
    <header class="mb-6">
      <p class="text-[11px] tracking-[0.2em] text-mist-400">任务与估时</p>
      <h2 class="mt-1 text-2xl font-semibold text-mist-50">先填耗时，才排得动</h2>
      <p class="mt-2 text-xs text-mist-400">
        没有预计耗时的任务不会进计划。点一个档位即可，不用敲数字。
      </p>
    </header>

    <div class="mb-4 flex gap-1 rounded-xl bg-ink-900/60 p-1">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        class="flex-1 rounded-lg px-3 py-2 text-xs transition"
        :class="scope === tab.key ? 'bg-ink-700 text-mist-50' : 'text-mist-400 hover:text-mist-200'"
        @click="((scope = tab.key), load())"
      >
        {{ tab.label }}
      </button>
    </div>

    <p v-if="message" class="mb-3 text-xs text-mint-300">{{ message }}</p>
    <p v-if="loading" class="py-8 text-center text-sm text-mist-400">加载中…</p>

    <ul v-else class="space-y-2">
      <li
        v-for="task in tasks"
        :key="task.id"
        class="rounded-xl border border-ink-700/80 bg-ink-900/60 px-4 py-3"
      >
        <div class="flex items-start justify-between gap-4">
          <div class="min-w-0">
            <p class="truncate text-sm text-mist-50">
              <span
                v-if="priorityLabel(task.priority)"
                class="mr-2 rounded bg-ink-700 px-1.5 py-0.5 text-[10px] text-mist-300"
              >
                {{ priorityLabel(task.priority) }}
              </span>
              {{ task.title }}
            </p>
            <p class="mt-1 text-[11px] text-mist-400">
              <span v-if="task.due">{{ shortDate(task.due) }} 截止</span>
              <span v-else>无截止</span>
              <span v-if="task.estimate_hours !== null" class="ml-3">
                预计 {{ task.estimate_hours }}h · 已做 {{ task.spent_hours }}h · 剩余
                {{ task.remaining_hours }}h
              </span>
              <span v-else class="ml-3 text-flare-400">还没填预计耗时</span>
              <span v-if="task.progress !== null" class="ml-3">进度 {{ task.progress }}%</span>
            </p>
          </div>
        </div>

        <div class="mt-2.5 flex flex-wrap items-center gap-1.5">
          <button
            v-for="hours in chips"
            :key="hours"
            class="rounded-md border border-ink-600 px-2 py-1 text-[11px] text-mist-300 transition hover:border-mint-400/60 hover:text-mint-300"
            :class="task.estimate_hours === hours ? 'border-mint-400/60 text-mint-300' : ''"
            @click="estimate(task, hours)"
          >
            {{ hours }}h
          </button>
        </div>
      </li>
    </ul>

    <p v-if="empty" class="py-12 text-center text-sm text-mist-400">
      {{
        scope === 'unestimated'
          ? '没有缺估时的任务，可以开始排期了'
          : '这个范围里还没有任务，先去设置页同步滴答'
      }}
    </p>
  </div>
</template>
