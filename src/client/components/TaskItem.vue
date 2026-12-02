<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'

import type { TaskRow } from '@/api/types'
import { taskUrl } from '@/lib/dida'
import { dayDiff, parseRevealDays } from '@/lib/due'
import { useTodayStore } from '@/stores/today'

const props = defineProps<{ task: TaskRow }>()

const store = useTodayStore()

const WEEKDAY = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
const MAX_DAYS = 365
const PRESETS = [0, 1, 3, 7, 14, 30]

const done = computed(() => store.isDone(props.task.id))
const focused = computed(() => store.isFocused(props.task.id))
/** 别人被聚焦时，这一条变暗但还能点（点它就换成它聚焦） */
const dimmed = computed(() => store.isDimmed(props.task.id))

const link = computed(() => taskUrl(props.task.project_id, props.task.id))

/** 聚焦时展示的描述：读取中 / 没有描述 / 正文 / 失败 */
const detail = computed(() => store.detailOf(props.task.id))
const detailLoading = computed(() => !detail.value || detail.value.status === 'loading')
const detailError = computed(() => (detail.value?.status === 'error' ? detail.value.message : null))
/** null = 滴答里确实没写描述（加载中/失败在模板里已先排除） */
const detailText = computed(() => (detail.value?.status === 'ready' ? detail.value.content : null))

// 聚焦（含刷新后自动恢复的聚焦）才去读正文；不聚焦不发请求
watch(
  focused,
  (on) => {
    if (on) void store.loadDetail(props.task.id)
  },
  { immediate: true },
)

/**
 * 行的观感：聚焦 > 变暗 > 已完成 > 普通。
 * 聚焦态用薄荷边框 + 淡底，变暗态只降透明度，保留可点的感觉。
 */
const rowClass = computed(() => {
  if (focused.value) return 'border-mint-400/60 bg-ink-800/80 ring-1 ring-mint-400/30'
  if (dimmed.value) return 'border-ink-700/30 bg-ink-900/20 opacity-30 hover:opacity-70'
  if (done.value) return 'border-ink-700/40 bg-ink-900/30'
  return 'border-ink-700/80 bg-ink-900/70 hover:border-ink-600'
})

/**
 * 日期描述：
 * - 逾期：`已逾期3天`
 * - 今天：`今日`
 * - 未来：`12月3日·周四·还剩2天`
 * - 没有到期日：`无日期`
 */
const due = computed<{ text: string; cls: string }>(() => {
  const value = props.task.due
  if (!value) return { text: '无日期', cls: 'text-mist-400' }
  const diff = dayDiff(value, store.day)

  if (diff < 0) return { text: `已逾期${-diff}天`, cls: 'text-rose-400' }
  if (diff === 0) return { text: '今日', cls: 'text-mint-300' }

  const [, month, day] = value.split('-')
  const weekday = WEEKDAY[new Date(`${value}T00:00:00`).getDay()]
  return {
    text: `${Number(month)}月${Number(day)}日·${weekday}·还剩${diff}天`,
    cls: diff === 1 ? 'text-mist-200' : 'text-mist-300',
  }
})

const editing = ref(false)
// type="number" 的 v-model 会给 number（清空时是空字符串），所以这里不能当 string 用
const draft = ref<string | number>('')
const saveError = ref<string | null>(null)
const inputEl = ref<HTMLInputElement | null>(null)

function openEditor(): void {
  draft.value = props.task.reveal_days == null ? '' : String(props.task.reveal_days)
  saveError.value = null
  editing.value = true
  void nextTick(() => inputEl.value?.focus())
}

async function save(days: number | null): Promise<void> {
  if (days !== null && (!Number.isInteger(days) || days < 0 || days > MAX_DAYS)) {
    saveError.value = `填 0 到 ${MAX_DAYS} 之间的整数`
    return
  }
  saveError.value = null
  try {
    await store.setRevealDays(props.task.id, days)
    editing.value = false
  } catch (err) {
    saveError.value = err instanceof Error ? err.message : '保存失败'
  }
}

/** 输入框回车/点保存：空 = 清除阈值（永远显示）。 */
function saveDraft(): void {
  const parsed = parseRevealDays(draft.value, MAX_DAYS)
  if (parsed === 'invalid') {
    saveError.value = `填 0 到 ${MAX_DAYS} 之间的整数`
    return
  }
  void save(parsed)
}
</script>

<template>
  <li
    class="group flex cursor-pointer items-start gap-4 rounded-xl border px-4 py-3.5 transition duration-200"
    :class="rowClass"
    :title="focused ? '点击取消聚焦' : '点击聚焦这个任务'"
    @click="store.toggleFocus(task.id)"
  >
    <button
      class="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition"
      :class="
        done
          ? 'border-mint-400 bg-mint-400 text-ink-950 hover:border-mist-400 hover:bg-mist-400'
          : 'border-ink-600 text-transparent hover:border-mint-400'
      "
      :title="done ? '取消完成' : '标记完成'"
      @click.stop="store.toggle(task.id)"
    >
      <span class="text-[11px] leading-none">✓</span>
    </button>

    <div class="min-w-0 flex-1">
      <p
        class="truncate text-sm font-medium"
        :class="done ? 'text-mist-400 line-through' : 'text-mist-50'"
      >
        {{ task.title }}
      </p>
      <div class="mt-1 flex flex-wrap items-center gap-1.5">
        <span class="text-[11px]" :class="due.cls">{{ due.text }}</span>
        <span
          v-for="tag in task.tags"
          :key="tag"
          class="rounded border border-ink-600 px-1.5 py-0.5 text-[10px] text-mist-400"
        >
          #{{ tag }}
        </span>
        <span
          v-if="task.reveal_days !== null"
          class="rounded border border-flare-400/40 bg-flare-400/10 px-1.5 py-0.5 text-[10px] text-flare-400"
          title="还剩天数大于这个数时会收进折叠区"
        >
          剩 {{ task.reveal_days }} 天内才显示
        </span>
      </div>

      <!-- 聚焦时才展示描述：读滴答最新内容，没有就明说「没有描述」 -->
      <div
        v-if="focused"
        class="mt-2 rounded-lg border border-ink-700/60 bg-ink-950/50 px-3 py-2"
        @click.stop
      >
        <p v-if="detailLoading" class="text-[11px] text-mist-400/60">读取描述中…</p>
        <button
          v-else-if="detailError"
          class="text-left text-[11px] text-rose-400 transition hover:text-rose-300"
          title="点击重试"
          @click="store.loadDetail(task.id)"
        >
          {{ detailError }}（点击重试）
        </button>
        <p v-else-if="detailText === null" class="text-[12px] text-mist-400/60">没有描述</p>
        <p
          v-else
          class="max-h-64 overflow-auto whitespace-pre-wrap break-words text-[12px] leading-relaxed text-mist-200"
        >
          {{ detailText }}
        </p>
      </div>

      <div
        v-if="editing"
        class="mt-2 rounded-lg border border-ink-600 bg-ink-950/70 px-2.5 py-2"
        @click.stop
      >
        <div class="flex flex-wrap items-center gap-1.5 text-[11px] text-mist-300">
          <span>还剩</span>
          <input
            ref="inputEl"
            v-model="draft"
            type="number"
            min="0"
            :max="MAX_DAYS"
            inputmode="numeric"
            placeholder="7"
            class="w-14 rounded border border-ink-600 bg-ink-900 px-1.5 py-1 text-center font-mono text-mist-50 outline-none focus:border-mint-400/60"
            @keyup.enter="saveDraft"
            @keyup.esc="editing = false"
          />
          <span>天内才显示</span>
          <button
            class="rounded bg-mint-400 px-2 py-1 font-medium text-ink-950 transition hover:bg-mint-300"
            @click="saveDraft"
          >
            保存
          </button>
          <button
            v-if="task.reveal_days !== null"
            class="rounded border border-ink-600 px-2 py-1 transition hover:bg-ink-800"
            @click="save(null)"
          >
            取消折叠
          </button>
          <button class="px-1 py-1 text-mist-400 hover:text-mist-200" @click="editing = false">
            关闭
          </button>
        </div>

        <div class="mt-1.5 flex flex-wrap items-center gap-1">
          <span class="text-[11px] text-mist-400/70">快捷</span>
          <button
            v-for="n in PRESETS"
            :key="n"
            class="rounded border border-ink-600 px-2 py-0.5 text-[11px] text-mist-300 transition hover:border-mint-400/50 hover:text-mint-300"
            @click="save(n)"
          >
            {{ n === 0 ? '当天' : `${n}天` }}
          </button>
        </div>

        <p class="mt-1 text-[11px] text-mist-400/60">
          还剩天数大于这个数，就收进列表底部的折叠区。
        </p>
        <p v-if="saveError" class="mt-1 text-[11px] text-rose-400">{{ saveError }}</p>
      </div>
    </div>

    <div class="mt-0.5 flex shrink-0 items-center gap-0.5">
      <a
        :href="link"
        target="_blank"
        rel="noopener noreferrer"
        class="rounded-lg border border-transparent p-1 text-mist-400 opacity-40 transition group-hover:opacity-100 hover:border-ink-600 hover:text-mist-200 focus:opacity-100"
        title="在滴答清单里打开这个任务"
        @click.stop
      >
        <svg
          viewBox="0 0 16 16"
          class="h-4 w-4"
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M13 3 4 12" />
          <path d="M6 3h7v7" />
        </svg>
      </a>

      <button
        v-if="task.due"
        class="rounded-lg border border-transparent p-1 text-mist-400 opacity-40 transition group-hover:opacity-100 hover:border-ink-600 hover:text-mist-200 focus:opacity-100"
        :title="task.reveal_days === null ? '设置「还剩几天才显示」' : '修改显示阈值'"
        @click.stop="openEditor"
      >
        <svg
          viewBox="0 0 16 16"
          class="h-4 w-4"
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <circle cx="8" cy="8" r="6" />
          <path d="M8 4.5V8l2.5 1.5" />
        </svg>
      </button>
    </div>
  </li>
</template>
