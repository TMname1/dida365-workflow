<script setup lang="ts">
import { computed } from 'vue'

import type { PlanItem } from '@/api/types'

const props = defineProps<{ item: PlanItem }>()
const emit = defineEmits<{ done: [id: number]; undo: [id: number]; lock: [id: number] }>()

const frozen = computed(() => props.item.origin === 'frozen')
const isDone = computed(() => props.item.status === 'done')

// 徽章只说事实：一项可以同时"已发布"且"已锁定"，两个标签各自成立。
const BADGE: Record<string, { text: string; cls: string }> = {
  published: { text: '已发布', cls: 'border-mint-400/40 text-mint-300' },
  locked: { text: '已锁定', cls: 'border-mist-400/40 text-mist-200' },
  in_progress: { text: '进行中', cls: 'border-mint-400/30 text-mint-400' },
  done: { text: '已完成', cls: 'border-ink-600 text-mist-400' },
  frozen: { text: '今日不重排', cls: 'border-ink-600 text-mist-400' },
}

const badges = computed(() =>
  (props.item.flags ?? []).map((f) => BADGE[f] ?? { text: f, cls: 'border-ink-600 text-mist-400' }),
)

const accent = computed(() => {
  if (isDone.value) return 'border-ink-700/40 bg-ink-900/30'
  if (frozen.value) return 'border-ink-700 bg-ink-900/50'
  return 'border-ink-700/80 bg-ink-900/70'
})
</script>

<template>
  <li
    class="group flex items-start gap-4 rounded-xl border px-4 py-3.5 transition hover:border-ink-600"
    :class="accent"
  >
    <button
      class="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition"
      :class="
        isDone
          ? 'border-mint-400 bg-mint-400 text-ink-950 hover:border-mist-400 hover:bg-mist-400'
          : 'border-ink-600 text-transparent hover:border-mint-400'
      "
      :disabled="item.id === null"
      :title="isDone ? '取消完成' : '标记完成'"
      @click="
        item.id !== null && (isDone ? emit('undo', item.id) : emit('done', item.id))
      "
    >
      <span class="text-[11px] leading-none">{{ '✓' }}</span>
    </button>

    <div class="min-w-0 flex-1">
      <div class="flex items-center gap-2">
        <p
          class="truncate text-sm font-medium"
          :class="isDone ? 'text-mist-400 line-through' : 'text-mist-50'"
        >
          {{ item.title }}
        </p>
        <span
          v-for="badge in badges"
          :key="badge.text"
          class="shrink-0 rounded border px-1.5 py-0.5 text-[10px]"
          :class="badge.cls"
        >
          {{ badge.text }}
        </span>
      </div>
      <p class="mt-1 truncate text-[11px] text-mist-400">{{ item.reason }}</p>
    </div>

    <div class="flex shrink-0 items-center gap-3">
      <span class="text-sm tnum text-mist-200">{{ item.hours.toFixed(1) }}h</span>
      <button
        class="text-[11px] text-mist-400 opacity-0 transition group-hover:opacity-100 hover:text-mist-50"
        :title="item.locked ? '已锁定，点击解锁' : '锁定（重排时不动它）'"
        @click="item.id !== null && emit('lock', item.id)"
      >
        {{ item.locked ? '🔒' : '🔓' }}
      </button>
    </div>
  </li>
</template>
