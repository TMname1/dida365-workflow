<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { api } from '@/api'
import type { FocusOpenTask, FocusOpenTasks } from '@/api/types'

/**
 * 时间记录：只负责往「专注清单」里喂任务。
 * 真正的合并（两条同名任务 → 一条专注记录）仍由后端每天 00:00 那一轮做，
 * 所以这里建完不用等，页面会说明「什么时候会变成记录」。
 */

const data = ref<FocusOpenTasks | null>(null)
const loading = ref(false)
const setupError = ref<string | null>(null)
const errorRef = ref<string | null>(null)
const notice = ref<string | null>(null)

const title = ref('专注')
const content = ref('')
const due = ref(dtNow())
const creating = ref(false)

const pairingId = ref<string | null>(null)
const pairAt = ref('')
const pairing = ref(false)

/** 失败原因 → 人话；后端 skipped 的 reason 与迁移逻辑一一对应 */
const reasonText: Record<string, string> = {
  unpaired: '落单',
  future: '时间还没到',
  too_short: '两条挨得太近',
  too_long: '两条间隔太长',
  all_day: '全天任务',
}

function pad(n: number): string {
  return String(n).padStart(2, '0')
}

/** 本机此刻，`YYYY-MM-DDTHH:mm`（datetime-local 的取值格式） */
function dtNow(): string {
  const now = new Date()
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`
}

/** 后端此刻的本地日期，用它当「今天」，避免本机时钟跨天时前后端不一致 */
const dayIso = computed(() => (data.value ? data.value.now.slice(0, 10) : ''))

/** `YYYY-MM-DDTHH:mm` 不带偏移，按浏览器本地时区解析 → 带时区的 ISO */
function isoAt(local: string): string {
  return new Date(local).toISOString()
}

function fmtTime(iso: string | Date): string {
  const at = iso instanceof Date ? iso : new Date(iso)
  return `${pad(at.getHours())}:${pad(at.getMinutes())}`
}

/** 不是今天的时刻带上日期（跨年再带上年份），免得「08:00」看不出是昨天 */
function fmtMoment(iso: string | Date): string {
  const at = iso instanceof Date ? iso : new Date(iso)
  const day = `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`
  if (day === dayIso.value) return fmtTime(at)
  const sameYear = day.slice(0, 4) === dayIso.value.slice(0, 4)
  return sameYear
    ? `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${fmtTime(at)}`
    : `${day} ${fmtTime(at)}`
}

function fmtDuration(minutes: number): string {
  if (minutes < 60) return `${minutes} 分钟`
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest ? `${hours} 小时 ${rest} 分` : `${hours} 小时`
}

function message(err: unknown): string {
  return err instanceof Error ? err.message : '操作失败'
}

async function load() {
  loading.value = true
  errorRef.value = null
  try {
    data.value = await api.focusTasks()
    setupError.value = null
  } catch (err) {
    data.value = null
    setupError.value = message(err)
  } finally {
    loading.value = false
  }
}

async function create() {
  if (!data.value) return
  creating.value = true
  errorRef.value = null
  notice.value = null
  try {
    const entry = await api.focusCreateTask({
      title: title.value,
      content: content.value,
      due: isoAt(due.value),
    })
    notice.value = `已创建「${entry.title}」${fmtMoment(entry.due)}`
    content.value = ''
    await load()
  } catch (err) {
    errorRef.value = message(err)
  } finally {
    creating.value = false
  }
}

const pairTarget = computed(() => {
  if (!pairingId.value) return null
  return data.value?.tasks.find((task) => task.task_id === pairingId.value) ?? null
})

/** 新任务与原任务凑出来的那一对：预览起止与时长，顺带判断是否越界 */
const pairDraft = computed(() => {
  const target = pairTarget.value
  if (!target || !pairAt.value) return null
  const mine = new Date(isoAt(pairAt.value))
  const theirs = new Date(target.due)
  const start = mine < theirs ? mine : theirs
  const end = mine < theirs ? theirs : mine
  const minutes = Math.round((end.getTime() - start.getTime()) / 60000)
  const { min_minutes: min, max_minutes: max } = data.value!
  let warn: string | null = null
  if (minutes === 0) warn = '和原任务时间相同，配对时长为 0'
  else if (minutes < min) warn = `只有 ${minutes} 分钟，至少要 ${min} 分钟`
  else if (minutes > max) warn = `${fmtDuration(minutes)}，超过上限 ${fmtDuration(max)}`
  return { start, end, minutes, warn }
})

function startPair(task: FocusOpenTask) {
  pairingId.value = task.task_id
  pairAt.value = dtNow()
  errorRef.value = null
  notice.value = null
}

function cancelPair() {
  pairingId.value = null
  pairAt.value = ''
}

async function confirmPair() {
  const target = pairTarget.value
  if (!target || !pairDraft.value || pairDraft.value.warn) return
  pairing.value = true
  errorRef.value = null
  notice.value = null
  try {
    const result = await api.focusPairTask(target.task_id, isoAt(pairAt.value))
    const span = `${fmtMoment(result.start_at)} → ${fmtMoment(result.end_at)} · ${fmtDuration(result.minutes)}`
    notice.value = result.will_wait
      ? `已补上「${result.title}」${span}。结束时间还没到，到点之后的那一轮才会合并成专注记录。`
      : `已补上「${result.title}」${span}。下一轮（今晚 00:00，或在设置页点「立即执行」）会合并成专注记录。`
    pairingId.value = null
    pairAt.value = ''
    await load()
  } catch (err) {
    errorRef.value = message(err)
  } finally {
    pairing.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-2xl px-8 py-8">
    <header class="mb-6">
      <p class="text-[11px] tracking-[0.2em] text-mist-400">时间记录</p>
      <h2 class="mt-1 text-2xl font-semibold text-mist-50">记下开始与结束</h2>
      <p class="mt-2 text-[11px] leading-relaxed text-mist-400">
        这里只在「专注清单」里建任务，不会直接写专注记录。同一标题的两条任务按到期时间配对——早的是开始、晚的是结束，
        每天 00:00 自动合并成一条专注记录，然后把这两条任务删掉（滴答回收站可恢复）。
        昨天、前天没配上对的任务也会列在下面，可以直接补。
      </p>
    </header>

    <div
      v-if="setupError"
      class="rounded-2xl border border-flare-400/40 bg-flare-400/10 px-5 py-4 text-xs text-flare-400"
    >
      <p>{{ setupError }}</p>
      <RouterLink
        to="/settings"
        class="mt-2 inline-block text-mist-200 underline underline-offset-2"
      >
        去设置里选「专注清单」
      </RouterLink>
    </div>

    <template v-else>
      <p
        v-if="notice"
        class="mb-4 rounded-xl border border-mint-400/30 bg-mint-400/10 px-4 py-3 text-xs leading-relaxed text-mint-300"
      >
        {{ notice }}
      </p>
      <p
        v-if="errorRef"
        class="mb-4 rounded-xl border border-rose-400/40 bg-rose-400/10 px-4 py-3 text-xs leading-relaxed text-rose-400"
      >
        {{ errorRef }}
      </p>

      <section class="rounded-2xl border border-ink-700/70 bg-ink-900/60 p-5">
        <header class="mb-4 flex items-baseline justify-between gap-3">
          <div>
            <h3 class="text-sm font-medium text-mist-50">新建任务</h3>
            <p class="mt-1 text-[11px] text-mist-400">日期不限，补历史时间也行。</p>
          </div>
          <span v-if="data" class="shrink-0 text-[11px] text-mist-400">
            {{ data.list_name }}
          </span>
        </header>

        <label class="block">
          <span class="text-[11px] text-mist-400">名称</span>
          <input
            v-model="title"
            maxlength="200"
            spellcheck="false"
            placeholder="写周报"
            class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none placeholder:text-mist-400/40 focus:border-mint-400/60"
          />
          <span class="mt-1 block text-[11px] text-mist-400">
            要配成一对，两条任务的名称必须完全一样（不做空格/大小写归一）。
          </span>
        </label>

        <label class="mt-3 block">
          <span class="text-[11px] text-mist-400">描述（可选）</span>
          <textarea
            v-model="content"
            rows="2"
            maxlength="3000"
            placeholder="合并成专注记录时会作为备注（取「开始」那条的描述）"
            class="mt-1 w-full resize-none rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none placeholder:text-mist-400/40 focus:border-mint-400/60"
          />
        </label>

        <div class="mt-3 flex flex-wrap items-end gap-3">
          <label class="block">
            <span class="text-[11px] text-mist-400">时间</span>
            <div class="mt-1 flex items-center gap-2">
              <input
                v-model="due"
                type="datetime-local"
                required
                class="rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none [color-scheme:dark] focus:border-mint-400/60"
              />
              <button
                class="rounded-lg border border-ink-600 px-3 py-2 text-[11px] text-mist-200 transition hover:bg-ink-800"
                @click="due = dtNow()"
              >
                现在
              </button>
            </div>
          </label>

          <button
            class="ml-auto rounded-lg bg-mint-400 px-4 py-2 text-xs font-medium text-ink-950 transition hover:bg-mint-300 disabled:opacity-50"
            :disabled="creating || !data || !title.trim() || !due"
            @click="create"
          >
            {{ creating ? '创建中…' : '创建任务' }}
          </button>
        </div>

        <p class="mt-3 text-[11px] leading-relaxed text-mist-400/70">
          单条任务不会变成记录：一段专注要两条同名任务（开始 + 结束）。建完第一条，它会出现在下面的
          「未配对」里，直接在那一行补第二条更快。
        </p>
      </section>

      <section class="mt-4 rounded-2xl border border-ink-700/70 bg-ink-900/60 p-5">
        <header class="mb-3 flex items-baseline justify-between gap-3">
          <div>
            <h3 class="text-sm font-medium text-mist-50">还没配成对</h3>
            <p class="mt-1 text-[11px] text-mist-400">
              同名任务两两配对之后没被合并的任务，包含昨天、前天遗留的。
            </p>
          </div>
          <button
            class="shrink-0 rounded-lg border border-ink-600 px-3 py-1.5 text-[11px] text-mist-200 transition hover:bg-ink-800 disabled:opacity-50"
            :disabled="loading"
            @click="load"
          >
            {{ loading ? '读取中…' : '刷新' }}
          </button>
        </header>

        <p v-if="data && data.tasks.length === 0" class="text-[11px] text-mist-400">
          没有未配对的任务{{ data.pairs.length ? '，已经配好的都在下面' : '' }}。
        </p>

        <ul v-else class="space-y-2">
          <li
            v-for="task in data?.tasks ?? []"
            :key="task.task_id"
            class="rounded-xl border border-ink-700/60 bg-ink-950/50 px-3 py-2.5"
          >
            <div class="flex items-baseline gap-3">
              <span class="min-w-0 flex-1 truncate text-sm text-mist-50">{{ task.title }}</span>
              <span class="shrink-0 font-mono text-[11px] text-mist-400">
                {{ fmtMoment(task.due) }}
              </span>
              <button
                v-if="pairingId !== task.task_id"
                class="shrink-0 rounded-lg border border-ink-600 px-3 py-1 text-[11px] text-mist-200 transition hover:bg-ink-800 disabled:opacity-40"
                :disabled="task.is_all_day"
                :title="task.is_all_day ? '全天任务的时刻恒为 00:00，配对时长没有意义' : ''"
                @click="startPair(task)"
              >
                补一条配对
              </button>
            </div>

            <p
              v-if="task.reason && task.reason !== 'unpaired'"
              class="mt-1 text-[11px] text-flare-400"
            >
              还没合并：{{ reasonText[task.reason] ?? task.reason }}
            </p>

            <p
              v-if="task.content && pairingId !== task.task_id"
              class="mt-1 truncate text-[11px] text-mist-400/70"
            >
              {{ task.content }}
            </p>
            <p v-if="task.is_all_day" class="mt-1 text-[11px] text-flare-400">
              全天任务：时刻恒为 00:00，配不出有意义的时长，先在滴答里改成具体时间。
            </p>

            <div
              v-if="pairingId === task.task_id"
              class="mt-2 rounded-lg border border-ink-700/60 bg-ink-900/80 px-3 py-2.5"
            >
              <div class="flex flex-wrap items-center gap-2">
                <span class="text-[11px] text-mist-400">新任务时间</span>
                <input
                  v-model="pairAt"
                  type="datetime-local"
                  required
                  class="rounded-lg border border-ink-600 bg-ink-950 px-2 py-1 text-xs text-mist-50 outline-none [color-scheme:dark] focus:border-mint-400/60"
                />
                <button
                  class="rounded-lg border border-ink-600 px-2 py-1 text-[11px] text-mist-200 transition hover:bg-ink-800"
                  @click="pairAt = dtNow()"
                >
                  现在
                </button>
                <span class="text-[11px] text-mist-400">标题与描述会照抄原任务。</span>
              </div>

              <p
                v-if="pairDraft"
                class="mt-2 text-[11px]"
                :class="pairDraft.warn ? 'text-flare-400' : 'text-mist-200'"
              >
                {{ fmtMoment(pairDraft.start) }} → {{ fmtMoment(pairDraft.end) }} ·
                {{ fmtDuration(pairDraft.minutes) }}
                <span v-if="pairDraft.warn" class="text-flare-400">（{{ pairDraft.warn }}）</span>
              </p>

              <div class="mt-2 flex gap-2">
                <button
                  class="rounded-lg bg-mint-400 px-3 py-1.5 text-[11px] font-medium text-ink-950 transition hover:bg-mint-300 disabled:opacity-50"
                  :disabled="pairing || !pairDraft || !!pairDraft.warn"
                  @click="confirmPair"
                >
                  {{ pairing ? '创建中…' : '确认补上' }}
                </button>
                <button
                  class="rounded-lg border border-ink-600 px-3 py-1.5 text-[11px] text-mist-200 transition hover:bg-ink-800"
                  :disabled="pairing"
                  @click="cancelPair"
                >
                  取消
                </button>
              </div>
            </div>
          </li>
        </ul>

        <p v-if="data" class="mt-3 text-[11px] text-mist-400/70">
          配对时长要落在 1 分钟 ~ {{ fmtDuration(data.max_minutes) }} 之间：原任务不是今天的，
          把时间选到同一天即可。补上的两条任务会在下一轮（今晚
          00:00，或设置页「立即执行」）合并成专注记录。
        </p>
      </section>

      <section
        v-if="data && data.pairs.length"
        class="mt-4 rounded-2xl border border-ink-700/70 bg-ink-900/60 p-5"
      >
        <header class="mb-3">
          <h3 class="text-sm font-medium text-mist-50">已配对，等合并</h3>
          <p class="mt-1 text-[11px] text-mist-400">
            这些任务已经在清单里成对（昨天、前天遗留的也在里面），下一轮 00:00
            才会写成专注记录，然后把它们删掉。
          </p>
        </header>

        <ul class="space-y-2">
          <li
            v-for="pair in data.pairs"
            :key="`${pair.title}-${pair.start_at}`"
            class="rounded-xl border border-ink-700/60 bg-ink-950/50 px-3 py-2.5"
          >
            <div class="flex items-baseline gap-3">
              <span class="min-w-0 flex-1 truncate text-sm text-mist-50">{{ pair.title }}</span>
              <span class="shrink-0 font-mono text-[11px] text-mist-400">
                {{ fmtMoment(pair.start_at) }} → {{ fmtMoment(pair.end_at) }}
              </span>
              <span class="shrink-0 text-[11px] text-mist-400">{{
                fmtDuration(pair.minutes)
              }}</span>
            </div>
          </li>
        </ul>
      </section>
    </template>
  </div>
</template>
