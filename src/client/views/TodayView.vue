<script setup lang="ts">
import { computed, onMounted, ref, watch, watchEffect } from 'vue'
import { storeToRefs } from 'pinia'

import { humanDate } from '@/api/http'
import FoldedSection from '@/components/FoldedSection.vue'
import TaskItem from '@/components/TaskItem.vue'
import { dayDiff, splitTasks } from '@/lib/due'
import { buildRows } from '@/lib/tree'
import { useTodayStore } from '@/stores/today'
import type { DueCategory } from '@/stores/today'

const store = useTodayStore()
const { tasks, loading, error, listId, filterTag, category } = storeToRefs(store)

const TABS: { value: DueCategory; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'due', label: '有日期' },
  { value: 'nodue', label: '无日期' },
]

const counts = computed(() => ({
  all: tasks.value.length,
  due: tasks.value.filter((task) => task.due !== null).length,
  nodue: tasks.value.filter((task) => task.due === null).length,
}))

/** 先按分类筛，再拆成"直接显示 / 没到时间 / 已勾选"三堆。 */
const filtered = computed(() => {
  if (category.value === 'due') return tasks.value.filter((task) => task.due !== null)
  if (category.value === 'nodue') return tasks.value.filter((task) => task.due === null)
  return tasks.value
})

const split = computed(() => splitTasks(filtered.value, store.day, store.isDone))

/**
 * 主列表按 parentId 建树后再摊平渲染。
 * 分组只在「正常显示」这一堆里做：父子如果被拆到不同的堆（一个已勾选、一个没到时间），
 * 就不硬凑层级，各自平铺——否则会出现子任务悬空、父任务找不到的怪样子。
 */
const visibleRows = computed(() => buildRows(split.value.visible, store.isCollapsed))

/** 两个折叠栏各自独立展开，互不影响 */
const pendingExpanded = ref(false)
const doneExpanded = ref(false)

/** 可见的**可拖**无日期任务数：子任务不参与拖动，别把它算进去 */
const draggableCount = computed(
  () => split.value.visible.filter((task) => task.due === null && task.parent_id === null).length,
)

/** 分类里的完成数：跟着筛选走，避免出现「已完成 3 / 1」 */
const filteredDone = computed(() => filtered.value.filter((task) => store.isDone(task.id)).length)

const pendingHint = computed(() => {
  const pending = split.value.pending
  if (pending.length === 0) return ''
  const earliest = Math.min(...pending.map((task) => dayDiff(task.due as string, store.day)))
  return `最早 ${earliest} 天后到期`
})

// 聚焦的任务一旦被勾掉（收进折叠栏），还留着聚焦会让整页都暗下来却看不到焦点
watchEffect(() => {
  const id = store.focusedId
  if (id !== null && !split.value.visible.some((task) => task.id === id)) store.clearFocus()
})

// 换分类时两个折叠栏都收起来，免得看到一堆跟当前筛选无关的任务
watch(category, () => {
  pendingExpanded.value = false
  doneExpanded.value = false
})

/** 列表副标题：说明当前是按什么筛出来的。 */
const scopeHint = computed(() =>
  filterTag.value ? `只含 #${filterTag.value}` : '未设置标签，含全部任务',
)

const emptyHint = computed(() => {
  if (tasks.value.length > 0 && filtered.value.length === 0) {
    return category.value === 'due' ? '没有带到期日的任务' : '没有无日期的任务'
  }
  return filterTag.value
    ? `没有带 #${filterTag.value} 标签的未完成任务`
    : '这个清单里没有未完成任务'
})

onMounted(store.load)
</script>

<template>
  <div class="mx-auto max-w-3xl px-8 py-8">
    <header class="mb-6 flex items-end justify-between gap-4">
      <div>
        <p class="text-[11px] tracking-[0.2em] text-mist-400">待办</p>
        <h2 class="mt-1 text-2xl font-semibold text-mist-50">{{ humanDate(store.day) }}</h2>
      </div>
      <div class="flex items-center gap-3 text-[11px] text-mist-400">
        <span class="tnum">已完成 {{ filteredDone }} / {{ filtered.length }}</span>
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
      <p class="mt-1 text-xs text-mist-400">
        去设置里选清单（或全部清单）和标签，就会自动列出任务。
      </p>
      <RouterLink
        to="/settings"
        class="mt-4 inline-block rounded-lg bg-mint-400 px-4 py-2 text-xs font-medium text-ink-950 transition hover:bg-mint-300"
      >
        去设置
      </RouterLink>
    </div>

    <template v-else>
      <div class="mb-2.5 flex items-baseline gap-2">
        <h3 class="text-[11px] tracking-[0.2em] text-mist-400">
          共 <span class="tnum">{{ filtered.length }}</span> 项
        </h3>
        <span class="text-[11px] text-mist-400/60">· {{ scopeHint }}</span>
      </div>

      <div class="mb-3 flex flex-wrap items-center gap-1.5">
        <button
          v-for="tab in TABS"
          :key="tab.value"
          class="rounded-lg border px-2.5 py-1 text-[11px] transition"
          :class="
            category === tab.value
              ? 'border-ink-600 bg-ink-800 text-mist-50'
              : 'border-transparent text-mist-400 hover:bg-ink-900 hover:text-mist-200'
          "
          @click="store.setCategory(tab.value)"
        >
          {{ tab.label }}
          <span class="tnum text-mist-400/70">{{ counts[tab.value] }}</span>
        </button>

        <button
          v-if="store.focusedId"
          class="ml-auto rounded-lg border border-mint-400/50 bg-mint-400/10 px-2.5 py-1 text-[11px] text-mint-300 transition hover:bg-mint-400/20"
          title="点击任务本身也能取消聚焦"
          @click="store.clearFocus()"
        >
          退出聚焦 ✕
        </button>
      </div>

      <p
        v-if="filtered.length === 0"
        class="rounded-xl border border-dashed border-ink-700/60 px-4 py-6 text-center text-xs text-mist-400"
      >
        {{ emptyHint }}
      </p>

      <template v-else>
        <p v-if="draggableCount >= 2" class="mb-2 text-[11px] text-mist-400/70">
          无日期的任务可以按住拖动排序，顺序会存在服务端
        </p>

        <ul v-if="visibleRows.length > 0" class="space-y-2">
          <TaskItem
            v-for="row in visibleRows"
            :key="row.task.id"
            :task="row.task"
            :depth="row.depth"
            :child-count="row.childCount"
            :collapsed="row.collapsed"
            @toggle-collapse="store.toggleCollapse(row.task.id)"
          />
        </ul>

        <p
          v-if="visibleRows.length === 0"
          class="rounded-xl border border-dashed border-ink-700/60 px-4 py-5 text-center text-xs text-mist-400"
        >
          剩下的任务要么已勾选、要么还没到显示时间，展开下面的折叠栏看看。
        </p>

        <FoldedSection
          v-if="split.pending.length > 0"
          v-model:expanded="pendingExpanded"
          :tasks="split.pending"
          label="没到显示时间"
          :hint="pendingHint"
        />

        <FoldedSection
          v-if="split.done.length > 0"
          v-model:expanded="doneExpanded"
          :tasks="split.done"
          label="已勾选完成"
        />
      </template>
    </template>

    <p v-if="listId && tasks.length > 0" class="mt-6 text-[11px] leading-relaxed text-mist-400">
      勾选和聚焦只记在这台浏览器里，不会写回滴答，第二天自动清空；显示阈值和无日期任务的拖动顺序存在服务端，跟着任务走。
    </p>
  </div>
</template>
