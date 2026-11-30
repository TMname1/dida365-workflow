<script setup lang="ts">
import { computed } from 'vue'

import type { PlanItem } from '@/api/types'

const props = defineProps<{ item: PlanItem }>()
const emit = defineEmits<{ done: [id: number]; lock: [id: number] }>()

const frozen = computed(() => props.item.origin === 'frozen')
const isDone = computed(() => props.item.status === 'done')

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
          ? 'border-mint-400 bg-mint-400 text-ink-950'
          : 'border-ink-600 text-transparent hover:border-mint-400'
      "
      :disabled="isDone || item.id === null"
      :title="isDone ? '已完成' : '标记完成'"
      @click="item.id !== null && emit('done', item.id)"
    >
      <span class="text-[11px] leading-none">✓</span>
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
          v-if="frozen"
          class="shrink-0 rounded bg-ink-700 px-1.5 py-0.5 text-[10px] text-mist-400"
        >
          已发布
        </span>
      </div>
      <p class="mt-1 truncate text-[11px] text-mist-400">{{ item.reason }}</p>
    </div>

    <div class="flex shrink-0 items-center gap-3">
      <span class="text-sm tnum text-mist-200">{{ item.hours.toFixed(1) }}h</span>
      <button
        class="text-[11px] text-mist-400 opacity-0 transition group-hover:opacity-100 hover:text-mist-50"
        title="锁定/解锁"
        @click="item.id !== null && emit('lock', item.id)"
      >
        {{ frozen ? '🔒' : '🔓' }}
      </button>
    </div>
  </li>
</template>
