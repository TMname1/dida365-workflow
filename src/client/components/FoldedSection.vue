<script setup lang="ts">
import type { TaskRow } from '@/api/types'
import TaskItem from '@/components/TaskItem.vue'

/**
 * 列表底部的折叠栏：一行标题 + 展开后才渲染的任务。
 *
 * 展开状态由父级 `v-model:expanded` 控制 —— 换分类时父级统一收起来，
 * 两个栏各自独立，互不影响。
 */
defineProps<{
  tasks: TaskRow[]
  /** 标题里的说明，拼成「还有 N 项{label}」 */
  label: string
  /** 标题末尾的补充信息（如「最早 15 天后到期」） */
  hint?: string
}>()

const expanded = defineModel<boolean>('expanded', { default: false })
</script>

<template>
  <div class="mt-3 overflow-hidden rounded-xl border border-dashed border-ink-600/80 bg-ink-900/40">
    <button
      class="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition hover:bg-ink-800/40"
      @click="expanded = !expanded"
    >
      <span class="text-xs text-mist-200">
        还有 <span class="tnum font-medium">{{ tasks.length }}</span> 项{{ label }}
        <span v-if="hint" class="text-mist-400/70"> · {{ hint }}</span>
      </span>
      <span class="shrink-0 text-[11px] text-mist-400">
        {{ expanded ? '收起 ▲' : '展开 ▼' }}
      </span>
    </button>

    <ul v-if="expanded" class="space-y-2 px-2 pb-3">
      <TaskItem v-for="task in tasks" :key="task.id" :task="task" />
    </ul>
  </div>
</template>
