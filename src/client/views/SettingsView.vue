<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import { api } from '@/api'
import type { AppSettings, AuthStatus, Health } from '@/api/types'

const health = ref<Health | null>(null)
const auth = ref<AuthStatus | null>(null)
const stats = ref<Record<string, number> | null>(null)
const message = ref<string | null>(null)
const busy = ref(false)

const form = reactive<AppSettings>({
  sched_tags: ['sched'],
  plan_project_name: '⏱ 今日计划',
  default_daily_hours: 4,
  buffer_ratio: 0.8,
  infeasible_ratio: 1,
  max_task_day_hours: 3,
  min_slice_minutes: 30,
  horizon_days: 7,
  retention_days: 7,
  workday: ['09:00', '21:00'],
  progress_mode: 'unknown',
})

const tagsText = ref('sched')

async function load() {
  const [healthRow, authRow, settingsRow] = await Promise.all([
    api.health(),
    api.authStatus(),
    api.settings(),
  ])
  health.value = healthRow
  auth.value = authRow
  Object.assign(form, settingsRow)
  tagsText.value = settingsRow.sched_tags.join(', ')
}

async function connect() {
  try {
    const { url } = await api.authorizeUrl()
    window.open(url, '_blank', 'noopener')
    message.value = '已打开授权页，同意后回到这里刷新状态'
  } catch {
    message.value = '未配置 DIDA_CLIENT_ID / DIDA_CLIENT_SECRET，先填仓库根目录的 .env'
  }
}

async function sync() {
  busy.value = true
  message.value = null
  try {
    stats.value = (await api.sync()) as unknown as Record<string, number>
    message.value = `同步完成：新增 ${stats.value.created}、更新 ${stats.value.updated}、完成 ${stats.value.completed}`
    await load()
  } catch (err) {
    message.value = err instanceof Error ? err.message : '同步失败'
  } finally {
    busy.value = false
  }
}

async function publish() {
  busy.value = true
  try {
    const result = await api.publish()
    message.value = `已写回滴答：新建 ${result.created} 条，跳过 ${result.skipped} 条`
  } catch (err) {
    message.value = err instanceof Error ? err.message : '写回失败'
  } finally {
    busy.value = false
  }
}

async function save() {
  busy.value = true
  try {
    const patch: Partial<AppSettings> = {
      ...form,
      sched_tags: tagsText.value
        .split(',')
        .map((tag) => tag.trim())
        .filter(Boolean),
    }
    Object.assign(form, await api.patchSettings(patch))
    message.value = '设置已保存'
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-3xl px-8 py-8">
    <header class="mb-6">
      <p class="text-[11px] tracking-[0.2em] text-mist-400">设置</p>
      <h2 class="mt-1 text-2xl font-semibold text-mist-50">连接与规则</h2>
    </header>

    <p
      v-if="message"
      class="mb-4 rounded-xl border border-ink-600 bg-ink-800/60 px-4 py-3 text-xs text-mist-200"
    >
      {{ message }}
    </p>

    <section class="rounded-2xl border border-ink-700/70 bg-ink-900/60 p-5">
      <h3 class="text-sm font-medium text-mist-200">滴答清单</h3>
      <div class="mt-3 grid gap-2 text-xs text-mist-400">
        <p>应用凭证：{{ health?.dida_configured ? '已配置' : '未配置（.env）' }}</p>
        <p>授权状态：{{ auth?.token_ready ? '已授权' : '未授权' }}</p>
        <p class="break-all">回调地址：{{ auth?.redirect_uri }}</p>
      </div>
      <div class="mt-4 flex flex-wrap gap-2">
        <button
          class="rounded-lg bg-mint-400 px-4 py-2 text-xs font-medium text-ink-950 transition hover:bg-mint-300"
          @click="connect"
        >
          去授权
        </button>
        <button
          class="rounded-lg border border-ink-600 px-4 py-2 text-xs text-mist-200 hover:bg-ink-800 disabled:opacity-50"
          :disabled="busy || !auth?.token_ready"
          @click="sync"
        >
          拉取任务
        </button>
        <button
          class="rounded-lg border border-ink-600 px-4 py-2 text-xs text-mist-200 hover:bg-ink-800 disabled:opacity-50"
          :disabled="busy || !auth?.token_ready"
          @click="publish"
        >
          写回今日计划
        </button>
      </div>
    </section>

    <section class="mt-4 rounded-2xl border border-ink-700/70 bg-ink-900/60 p-5">
      <h3 class="text-sm font-medium text-mist-200">排期规则</h3>
      <div class="mt-4 grid gap-4 sm:grid-cols-2">
        <label class="block">
          <span class="text-[11px] text-mist-400">参与排期的标签（逗号分隔）</span>
          <input
            v-model="tagsText"
            class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none focus:border-mint-400/60"
          />
        </label>
        <label class="block">
          <span class="text-[11px] text-mist-400">计划清单名称</span>
          <input
            v-model="form.plan_project_name"
            class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm text-mist-50 outline-none focus:border-mint-400/60"
          />
        </label>
        <label class="block">
          <span class="text-[11px] text-mist-400">默认每日可用（小时）</span>
          <input
            v-model.number="form.default_daily_hours"
            type="number"
            step="0.5"
            min="0"
            max="16"
            class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm tnum text-mist-50 outline-none focus:border-mint-400/60"
          />
        </label>
        <label class="block">
          <span class="text-[11px] text-mist-400">日常缓冲比例（0.8 = 只排八成）</span>
          <input
            v-model.number="form.buffer_ratio"
            type="number"
            step="0.05"
            min="0.3"
            max="1"
            class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm tnum text-mist-50 outline-none focus:border-mint-400/60"
          />
        </label>
        <label class="block">
          <span class="text-[11px] text-mist-400">单任务单日上限（小时）</span>
          <input
            v-model.number="form.max_task_day_hours"
            type="number"
            step="0.5"
            min="0.5"
            max="12"
            class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm tnum text-mist-50 outline-none focus:border-mint-400/60"
          />
        </label>
        <label class="block">
          <span class="text-[11px] text-mist-400">排期视野（天）</span>
          <input
            v-model.number="form.horizon_days"
            type="number"
            min="1"
            max="30"
            class="mt-1 w-full rounded-lg border border-ink-600 bg-ink-950 px-3 py-2 text-sm tnum text-mist-50 outline-none focus:border-mint-400/60"
          />
        </label>
      </div>

      <div class="mt-4 flex items-center justify-between">
        <p class="text-[11px] text-mist-400">
          进度模式：{{ form.progress_mode }}（跑一次探针脚本会自动识别）
        </p>
        <button
          class="rounded-lg bg-ink-700 px-4 py-2 text-xs text-mist-50 transition hover:bg-ink-600 disabled:opacity-50"
          :disabled="busy"
          @click="save"
        >
          保存设置
        </button>
      </div>
    </section>

    <section
      class="mt-4 rounded-2xl border border-ink-700/70 bg-ink-900/40 p-5 text-xs text-mist-400"
    >
      <h3 class="mb-2 text-sm font-medium text-mist-200">第一次用？按这个顺序</h3>
      <ol class="list-decimal space-y-1 pl-4">
        <li>在仓库根目录 .env 填 DIDA_CLIENT_ID / DIDA_CLIENT_SECRET</li>
        <li>
          跑 <code class="text-mist-200">uv run python src/server/scripts/dida_auth.py</code> 授权
        </li>
        <li>
          跑
          <code class="text-mist-200">uv run python src/server/scripts/probe_dida.py --write</code>
          确认进度模式
        </li>
        <li>在滴答里给要排期的任务打标签，然后点上面的「拉取任务」</li>
        <li>去「任务与估时」补耗时，回首页看成生成的计划</li>
      </ol>
    </section>
  </div>
</template>
