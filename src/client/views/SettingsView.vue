<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { api } from '@/api'
import type { AppSettings, AuthStatus, ListItem } from '@/api/types'

const form = reactive<AppSettings>({ list_id: '', filter_tag: '' })
const auth = ref<AuthStatus | null>(null)
const lists = ref<ListItem[]>([])
const message = ref<string | null>(null)
const errorRef = ref<string | null>(null)
const busy = ref(false)

/** 与后端 settings_store.ALL_LISTS 一致：遍历账号下所有清单 */
const ALL_LISTS = '*'

const isAll = computed(() => form.list_id.trim() === ALL_LISTS)

const openCount = computed(() => lists.value.filter((item) => !item.closed).length)
const archivedCount = computed(() => lists.value.filter((item) => item.closed).length)

const matched = computed(() => lists.value.find((item) => item.id === form.list_id.trim()))

/** 填的是分组 ID 时，把这个分组下的清单列出来，省得用户对着 ID 发愣。 */
const sameGroup = computed(() => {
  const id = form.list_id.trim()
  return id ? lists.value.filter((item) => item.group_id === id) : []
})

const listHint = computed<{ tone: 'ok' | 'warn'; text: string } | null>(() => {
  if (isAll.value) {
    return {
      tone: 'ok',
      text: `全部清单（跳过 ${archivedCount.value} 个已归档，共扫 ${openCount.value} 个），只保留带标签的任务`,
    }
  }
  const id = form.list_id.trim()
  if (!id || lists.value.length === 0) return null
  if (matched.value) {
    return matched.value.closed
      ? {
          tone: 'warn',
          text: `清单「${matched.value.name}」已归档：单独选中仍会读取，选「全部清单」时会被跳过。`,
        }
      : { tone: 'ok', text: `清单「${matched.value.name}」` }
  }
  if (sameGroup.value.length > 0) {
    const names = sameGroup.value.map((item) => item.name).join('、')
    return {
      tone: 'warn',
      text: `这是分组（文件夹）的 ID，里面有 ${sameGroup.value.length} 个清单：${names}。滴答 API 只能按清单读取，请从下面选一个具体清单。`,
    }
  }
  return {
    tone: 'warn',
    text: '这个 ID 不是清单。如果是从 #f/... 这种地址复制的，那属于分组或过滤器，不是清单；可以勾选下面的「读取全部清单」。',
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
          <option :value="ALL_LISTS">全部清单（{{ openCount }} 个，跳过已归档）</option>
          <option v-for="item in lists" :key="item.id" :value="item.id">
            {{ item.name }}{{ item.closed ? '（已归档）' : '' }}
          </option>
        </select>
      </label>

      <label class="mt-5 block">
        <span class="text-[11px] text-mist-400">非今日标签</span>
        <input
          v-model="form.filter_tag"
          placeholder="sched"
          spellcheck="false"
          class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none placeholder:text-mist-400/40 focus:border-mint-400/60"
        />
        <span class="mt-1 block text-[11px] text-mist-400">
          今天到期和已逾期的任务都会列出来，不看标签；这一项只决定「非今日」里显示哪些未来任务。
        </span>
      </label>

      <div class="mt-6 flex items-center justify-between">
        <p class="text-[11px] text-mist-400">
          授权：{{ auth?.token_ready ? '已授权' : '未授权' }}
        </p>
        <button
          class="rounded-lg bg-mint-400 px-4 py-2 text-xs font-medium text-ink-950 transition hover:bg-mint-300 disabled:opacity-50"
          :disabled="busy"
          @click="save"
        >
          保存
        </button>
      </div>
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
