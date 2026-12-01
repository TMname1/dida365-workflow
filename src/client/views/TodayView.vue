<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'

import { humanDate } from '@/api/http'
import type { TaskRow } from '@/api/types'
import { useTodayStore } from '@/stores/today'

const store = useTodayStore()
const { tasks, loading, error, doneCount, listId, filterTag, todayTasks, laterTasks } =
  storeToRefs(store)

const WEEKDAY = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

function dayDiff(due: string): number {
  const oneDay = 24 * 60 * 60 * 1000
  const target = new Date(`${due}T00:00:00`).getTime()
  const today = new Date(`${store.day}T00:00:00`).getTime()
  return Math.round((target - today) / oneDay)
}

type GroupKey = 'today' | 'later'

/**
 * 日期描述：
 * - 今日段（含逾期）：`今日` / `已逾期3天`
 * - 非今日段：`12月3日·周四·还剩2天`（<1 天的都归今日段）
 */
function dueInfo(task: TaskRow, group: GroupKey): { text: string; cls: string } {
  if (!task.due) return { text: '无日期', cls: 'text-mist-400' }
  const diff = dayDiff(task.due)

  if (group === 'today') {
    return diff < 0
      ? { text: `已逾期${-diff}天`, cls: 'text-rose-400' }
      : { text: '今日', cls: 'text-mint-300' }
  }

  const [, month, day] = task.due.split('-')
  const weekday = WEEKDAY[new Date(`${task.due}T00:00:00`).getDay()]
  return {
    text: `${Number(month)}月${Number(day)}日·${weekday}·还剩${diff}天`,
    cls: diff === 1 ? 'text-mist-200' : 'text-mist-300',
  }
}

const groups = computed(() => [
  {
    key: 'today' as GroupKey,
    label: '今日',
    hint: '今天到期 + 已逾期',
    items: todayTasks.value,
    empty: '今天没有到期的任务',
  },
  {
    key: 'later' as GroupKey,
    label: '非今日',
    hint: filterTag.value ? `只含 #${filterTag.value}` : '未设置标签，此段为空',
    items: laterTasks.value,
    empty: filterTag.value
      ? `没有带 #${filterTag.value} 标签的未来任务`
      : '设置里填一个标签，这里才会列出未来的任务',
  },
])

onMounted(store.load)
</script>

<template>
  <div class="mx-auto max-w-3xl px-8 py-8">
    <header class="mb-6 flex items-end justify-between gap-4">
      <div>
        <p class="text-[11px] tracking-[0.2em] text-mist-400">计划</p>
        <h2 class="mt-1 text-2xl font-semibold text-mist-50">{{ humanDate(store.day) }}</h2>
      </div>
      <div class="flex items-center gap-3 text-[11px] text-mist-400">
        <span class="tnum">已完成 {{ doneCount }} / {{ tasks.length }}</span>
        <button
          class="rounded-lg border border-ink-600 px-3 py-1.5 text-xs text-mist-200 transition hover:bg-ink-800 disabled:opacity-50"
          :disabled="loading"
          @click="store.refresh()"
        >
          {{ loading ? '刷新中…' : '刷新' }}
        </button>
      </div>
    </header>

    <p
      v-if="error"
      class="mb-4 rounded-xl border border-rose-400/40 bg-rose-400/10 px-4 py-3 text-sm text-rose-400"
    >
      {{ error }}
    </p>

    <p v-if="loading && tasks.length === 0" class="py-12 text-center text-sm text-mist-400">
      正在读取…
    </p>

    <div
      v-else-if="!listId"
      class="rounded-xl border border-dashed border-ink-600 px-6 py-12 text-center"
    >
      <p class="text-sm text-mist-200">还没有指定要读哪个清单</p>
      <p class="mt-1 text-xs text-mist-400">去设置里选清单（或全部清单）和标签，就会自动列出任务。</p>
      <RouterLink
        to="/settings"
        class="mt-4 inline-block rounded-lg bg-mint-400 px-4 py-2 text-xs font-medium text-ink-950 transition hover:bg-mint-300"
      >
        去设置
      </RouterLink>
    </div>

    <template v-else>
      <section v-for="group in groups" :key="group.key" class="mb-9 last:mb-0">
        <div class="mb-2.5 flex items-baseline gap-2">
          <h3 class="text-[11px] tracking-[0.2em] text-mist-400">{{ group.label }}</h3>
          <span class="tnum text-[11px] text-mist-400/60">{{ group.items.length }}</span>
          <span class="text-[11px] text-mist-400/60">· {{ group.hint }}</span>
        </div>

        <p
          v-if="group.items.length === 0"
          class="rounded-xl border border-dashed border-ink-700/60 px-4 py-6 text-center text-xs text-mist-400"
        >
          {{ group.empty }}
        </p>

        <ul v-else class="space-y-2">
          <li
            v-for="task in group.items"
            :key="task.id"
            class="group flex items-start gap-4 rounded-xl border px-4 py-3.5 transition"
            :class="
              store.isDone(task.id)
                ? 'border-ink-700/40 bg-ink-900/30'
                : 'border-ink-700/80 bg-ink-900/70 hover:border-ink-600'
            "
          >
            <button
              class="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition"
              :class="
                store.isDone(task.id)
                  ? 'border-mint-400 bg-mint-400 text-ink-950 hover:border-mist-400 hover:bg-mist-400'
                  : 'border-ink-600 text-transparent hover:border-mint-400'
              "
              :title="store.isDone(task.id) ? '取消完成' : '标记完成'"
              @click="store.toggle(task.id)"
            >
              <span class="text-[11px] leading-none">✓</span>
            </button>

            <div class="min-w-0 flex-1">
              <p
                class="truncate text-sm font-medium"
                :class="store.isDone(task.id) ? 'text-mist-400 line-through' : 'text-mist-50'"
              >
                {{ task.title }}
              </p>
              <div class="mt-1 flex flex-wrap items-center gap-1.5">
                <span class="text-[11px]" :class="dueInfo(task, group.key).cls">
                  {{ dueInfo(task, group.key).text }}
                </span>
                <span
                  v-for="tag in task.tags"
                  :key="tag"
                  class="rounded border border-ink-600 px-1.5 py-0.5 text-[10px] text-mist-400"
                >
                  #{{ tag }}
                </span>
              </div>
            </div>
          </li>
        </ul>
      </section>
    </template>

    <p v-if="listId && tasks.length > 0" class="mt-6 text-[11px] text-mist-400">
      勾选只记在这台浏览器里，不会写回滴答；第二天自动清空。
    </p>
  </div>
</template>
