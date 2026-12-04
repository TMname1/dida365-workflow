<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { api } from '@/api'
import type { AppSettings, AuthStatus, FocusPreview, FocusStatus, ListItem } from '@/api/types'

const form = reactive<AppSettings>({ list_id: '', filter_tag: '', focus_list_id: '' })
const auth = ref<AuthStatus | null>(null)
const lists = ref<ListItem[]>([])
const message = ref<string | null>(null)
const errorRef = ref<string | null>(null)
const busy = ref(false)

const focus = ref<FocusStatus | null>(null)
const preview = ref<FocusPreview | null>(null)
const focusBusy = ref(false)
const focusNote = ref<string | null>(null)
const focusError = ref<string | null>(null)

/** 后端给出的跳过原因 → 人话 */
const REASON_LABEL: Record<string, string> = {
  no_due_date: '没有到期时间',
  all_day: '全天任务',
  future: '时间还没到',
  too_short: '不足 1 分钟',
  too_long: '超过 12 小时',
  unpaired: '没有配对的同名任务',
}

function reasonLabel(reason: string): string {
  return REASON_LABEL[reason] ?? reason
}

function fmtMoment(value: string): string {
  const at = new Date(value)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`
}

/** 与后端 settings_store.ALL_LISTS 一致：遍历账号下所有清单 */
const ALL_LISTS = '*'

const isAll = computed(() => form.list_id.trim() === ALL_LISTS)

const matched = computed(() => lists.value.find((item) => item.id === form.list_id.trim()))

/** 已保存的清单可能已被归档/删除（后端不再返回它）：留一条占位项，免得下拉看起来是空的。 */
const unknownSelected = computed(() => {
  const id = form.list_id.trim()
  return id && id !== ALL_LISTS && lists.value.length > 0 && !matched.value ? id : ''
})

const unknownFocusSelected = computed(() => {
  const id = form.focus_list_id.trim()
  return id && lists.value.length > 0 && !lists.value.some((item) => item.id === id) ? id : ''
})

/** 填的是分组 ID 时，把这个分组下的清单列出来，省得用户对着 ID 发愣。 */
const sameGroup = computed(() => {
  const id = form.list_id.trim()
  return id ? lists.value.filter((item) => item.group_id === id) : []
})

const listHint = computed<{ tone: 'ok' | 'warn'; text: string } | null>(() => {
  if (isAll.value) {
    return {
      tone: 'ok',
      text: `全部清单（共 ${lists.value.length} 个），只保留带标签的任务`,
    }
  }
  const id = form.list_id.trim()
  if (!id || lists.value.length === 0) return null
  if (matched.value) return { tone: 'ok', text: `清单「${matched.value.name}」` }
  if (sameGroup.value.length > 0) {
    const names = sameGroup.value.map((item) => item.name).join('、')
    return {
      tone: 'warn',
      text: `这是分组（文件夹）的 ID，里面有 ${sameGroup.value.length} 个清单：${names}。滴答 API 只能按清单读取，请从下面选一个具体清单。`,
    }
  }
  return {
    tone: 'warn',
    text: '这个 ID 找不到对应清单（已归档、已删除的清单不会列出来）。如果是从 #f/... 这种地址复制的，那属于分组或过滤器，不是清单；可以勾选下面的「读取全部清单」。',
  }
})

async function loadLists() {
  try {
    lists.value = await api.lists()
  } catch {
    lists.value = []
  }
}

async function load() {
  const [settingsRow, authRow] = await Promise.all([api.settings(), api.authStatus()])
  Object.assign(form, settingsRow)
  auth.value = authRow
  if (authRow.token_ready) await loadLists()
  await loadFocus()
}

async function loadFocus() {
  try {
    focus.value = await api.focusStatus()
  } catch {
    focus.value = null
  }
}

function pickFromList(event: Event) {
  const value = (event.target as HTMLSelectElement).value
  if (value) form.list_id = value
}

function toggleAll(event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  form.list_id = checked ? ALL_LISTS : ''
}

async function save() {
  busy.value = true
  errorRef.value = null
  try {
    Object.assign(form, await api.patchSettings({ ...form }))
    message.value = '已保存，回「计划」页点「刷新」即可看到任务'
  } catch (err) {
    errorRef.value = err instanceof Error ? err.message : '保存失败'
  } finally {
    busy.value = false
  }
}

async function connect() {
  try {
    const { url } = await api.authorizeUrl()
    window.open(url, '_blank', 'noopener')
    message.value = '已打开授权页，同意后回到这里点「刷新」'
  } catch {
    errorRef.value = '未配置 DIDA_CLIENT_ID / DIDA_CLIENT_SECRET，先填仓库根目录的 .env'
  }
}

async function refresh() {
  busy.value = true
  errorRef.value = null
  message.value = null
  try {
    const stats = await api.sync()
    const skipped = stats.archived > 0 ? `（跳过 ${stats.archived} 个已归档）` : ''
    message.value = `扫描 ${stats.lists} 个清单${skipped}，拉取 ${stats.fetched} 条，新增 ${stats.created}，更新 ${stats.updated}，不在范围跳过 ${stats.skipped}`
    await loadLists()
  } catch (err) {
    errorRef.value = err instanceof Error ? err.message : '刷新失败'
  } finally {
    busy.value = false
  }
}

/** 专注清单要落到服务端才生效（预览/执行都是后端跑），所以每次操作前先 PATCH 一次。 */
async function persistFocusList(): Promise<boolean> {
  Object.assign(form, await api.patchSettings({ focus_list_id: form.focus_list_id }))
  return true
}

async function runPreview() {
  focusBusy.value = true
  focusError.value = null
  focusNote.value = null
  try {
    await persistFocusList()
    preview.value = await api.focusPreview()
    const { pairs, skipped } = preview.value
    focusNote.value = `可迁移 ${pairs.length} 组，跳过 ${skipped.length} 条。预览不会写入也不会删除。`
  } catch (err) {
    focusError.value = err instanceof Error ? err.message : '预览失败'
  } finally {
    focusBusy.value = false
  }
}

async function runMigrate() {
  focusBusy.value = true
  focusError.value = null
  focusNote.value = null
  preview.value = null
  try {
    await persistFocusList()
    const result = await api.focusMigrate()
    focusNote.value = result.message ?? `状态：${result.status}`
    await loadFocus()
  } catch (err) {
    focusError.value = err instanceof Error ? err.message : '执行失败'
    await loadFocus()
  } finally {
    focusBusy.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-2xl px-8 py-8">
    <header class="mb-6">
      <p class="text-[11px] tracking-[0.2em] text-mist-400">设置</p>
      <h2 class="mt-1 text-2xl font-semibold text-mist-50">读哪些任务</h2>
    </header>

    <p
      v-if="message"
      class="mb-4 rounded-xl border border-mint-400/30 bg-mint-400/10 px-4 py-3 text-xs text-mint-300"
    >
      {{ message }}
    </p>
    <p
      v-if="errorRef"
      class="mb-4 rounded-xl border border-rose-400/40 bg-rose-400/10 px-4 py-3 text-xs text-rose-400"
    >
      {{ errorRef }}
    </p>

    <section class="rounded-2xl border border-ink-700/70 bg-ink-900/60 p-5">
      <label class="block">
        <span class="text-[11px] text-mist-400">清单 ID</span>
        <input
          v-model="form.list_id"
          :disabled="isAll"
          :placeholder="isAll ? '全部清单' : '6b0a6ceee4b0a18c74d63bba'"
          spellcheck="false"
          class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 font-mono text-sm text-mist-50 outline-none placeholder:text-mist-400/40 focus:border-mint-400/60 disabled:text-mist-400 disabled:opacity-60"
        />
      </label>

      <p
        v-if="listHint"
        class="mt-1 text-[11px]"
        :class="listHint.tone === 'ok' ? 'text-mint-300' : 'text-flare-400'"
      >
        {{ listHint.text }}
      </p>
      <p v-else class="mt-1 text-[11px] text-mist-400">
        打开滴答里那个清单，地址栏里的那串就是；注意分组（文件夹）的 ID 不是清单 ID。
      </p>

      <label class="mt-3 flex items-start gap-2 text-[11px] text-mist-300">
        <input
          type="checkbox"
          class="mt-0.5 accent-mint-400"
          :checked="isAll"
          @change="toggleAll"
        />
        <span>
          读取全部清单（跨清单，跳过已归档）
          <span class="text-mist-400">
            ——滴答的「过滤器」在 Open API 里没有对应对象，选这一项再填标签最接近。
          </span>
        </span>
      </label>

      <label v-if="lists.length > 0" class="mt-3 block">
        <span class="text-[11px] text-mist-400">或从我的清单里选</span>
        <select
          :value="form.list_id"
          class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none focus:border-mint-400/60"
          @change="pickFromList"
        >
          <option value="">— 选择清单 —</option>
          <option :value="ALL_LISTS">全部清单（{{ lists.length }} 个）</option>
          <option v-if="unknownSelected" :value="unknownSelected">
            {{ unknownSelected }}（不在清单列表里）
          </option>
          <option v-for="item in lists" :key="item.id" :value="item.id">
            {{ item.name }}
          </option>
        </select>
      </label>

      <label class="mt-5 block">
        <span class="text-[11px] text-mist-400">过滤标签</span>
        <input
          v-model="form.filter_tag"
          placeholder="sched"
          spellcheck="false"
          class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none placeholder:text-mist-400/40 focus:border-mint-400/60"
        />
        <span class="mt-1 block text-[11px] text-mist-400">
          只列出带这个标签的未完成任务，不看到期日；留空则不过滤，清单里的任务全部列出。
        </span>
      </label>

      <div class="mt-6 flex items-center justify-between">
        <p class="text-[11px] text-mist-400">授权：{{ auth?.token_ready ? '已授权' : '未授权' }}</p>
        <button
          class="rounded-lg bg-mint-400 px-4 py-2 text-xs font-medium text-ink-950 transition hover:bg-mint-300 disabled:opacity-50"
          :disabled="busy"
          @click="save"
        >
          保存
        </button>
      </div>
    </section>

    <section class="mt-4 rounded-2xl border border-ink-700/70 bg-ink-900/60 p-5">
      <header class="mb-3">
        <h3 class="text-sm font-medium text-mist-50">专注记录</h3>
        <p class="mt-1 text-[11px] leading-relaxed text-mist-400">
          清单里同名的两条任务按到期时间配对——早的是开始、晚的是结束。每天 00:00
          自动写成一条专注记录，时长就是两者的真实时间差，然后把这两条任务删掉
          （删除后进滴答回收站，可恢复）。记录会关联「开始」那条任务，备注写它的
          任务描述。配对不上的、全天任务、时间还没到的，一律留着不动。
        </p>
        <p class="mt-1 text-[11px] leading-relaxed text-mist-400/70">
          注：滴答的私有接口只能写「番茄」类型的记录（`type` 会被服务端改写成 0），
          所以这些记录会进「今日番茄」计数，但专注时长不取整。
        </p>
      </header>

      <label class="block">
        <span class="text-[11px] text-mist-400">专注清单</span>
        <select
          v-model="form.focus_list_id"
          class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none focus:border-mint-400/60"
        >
          <option value="">— 不启用 —</option>
          <option v-if="unknownFocusSelected" :value="unknownFocusSelected">
            {{ unknownFocusSelected }}（不在清单列表里）
          </option>
          <option v-for="item in lists" :key="item.id" :value="item.id">
            {{ item.name }}
          </option>
        </select>
      </label>

      <p
        class="mt-2 text-[11px]"
        :class="focus?.web_token_ready ? 'text-mint-300' : 'text-flare-400'"
      >
        网页版 Cookie：{{ focus?.web_token_ready ? '已配置' : '未配置' }}
        <span class="text-mist-400">
          ——写专注记录只能走滴答网页版私有接口，需要把浏览器 Cookie 里的 t= 值填进 .env 的
          DIDA_WEB_TOKEN。
        </span>
      </p>

      <div class="mt-4 flex flex-wrap gap-2">
        <button
          class="rounded-lg border border-ink-600 px-4 py-2 text-xs text-mist-200 transition hover:bg-ink-800 disabled:opacity-50"
          :disabled="focusBusy || !form.focus_list_id"
          @click="runPreview"
        >
          预览配对
        </button>
        <button
          class="rounded-lg border border-rose-400/40 px-4 py-2 text-xs text-rose-400 transition hover:bg-rose-400/10 disabled:opacity-50"
          :disabled="focusBusy || !form.focus_list_id || !focus?.web_token_ready"
          @click="runMigrate"
        >
          立即执行（会写专注记录并删除任务）
        </button>
      </div>

      <p v-if="focusNote" class="mt-3 rounded-lg bg-ink-950/60 px-3 py-2 text-[11px] text-mist-200">
        {{ focusNote }}
      </p>
      <p v-if="focusError" class="mt-3 text-[11px] text-rose-400">{{ focusError }}</p>

      <div v-if="preview" class="mt-3 space-y-1">
        <div
          v-for="pair in preview.pairs"
          :key="pair.start_task_id"
          class="flex items-baseline justify-between gap-3 border-b border-ink-700/40 pb-1 text-[11px] last:border-0"
        >
          <span class="truncate text-mist-200">{{ pair.title }}</span>
          <span class="shrink-0 font-mono text-mist-400">
            {{ fmtMoment(pair.start_at) }} → {{ fmtMoment(pair.end_at) }} · {{ pair.minutes }} 分钟
          </span>
        </div>
        <p v-if="preview.skipped.length" class="pt-1 text-[11px] text-mist-400">
          跳过
          <span v-for="item in preview.skipped" :key="item.task_id">
            {{ item.title }}（{{ reasonLabel(item.reason) }}）
          </span>
        </p>
        <p v-if="preview.pairs.length === 0" class="text-[11px] text-mist-400">
          这个清单里还没有能配对的同名任务。
        </p>
      </div>

      <p v-if="focus && focus.status !== 'never'" class="mt-3 text-[11px] text-mist-400">
        上次运行：{{ focus.status }}
        <span v-if="focus.finished_at"> · {{ fmtMoment(focus.finished_at) }}</span>
        <span v-if="focus.stats">
          · 写入 {{ focus.stats.recorded }} 条，删除
          {{ focus.stats.deleted ?? focus.stats.completed ?? 0 }} 条，失败
          {{ focus.stats.failed }} 组
        </span>
        <span v-if="focus.error" class="text-rose-400"> · {{ focus.error }}</span>
      </p>
    </section>

    <div class="mt-4 flex flex-wrap gap-2">
      <button
        class="rounded-lg border border-ink-600 px-4 py-2 text-xs text-mist-200 transition hover:bg-ink-800"
        @click="connect"
      >
        去授权
      </button>
      <button
        class="rounded-lg border border-ink-600 px-4 py-2 text-xs text-mist-200 transition hover:bg-ink-800 disabled:opacity-50"
        :disabled="busy || !auth?.token_ready"
        @click="refresh"
      >
        立即刷新
      </button>
    </div>
  </div>
</template>
