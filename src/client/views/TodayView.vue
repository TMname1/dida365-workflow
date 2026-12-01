<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { storeToRefs } from 'pinia'

import CapacityCard from '@/components/plan/CapacityCard.vue'
import PlanItemRow from '@/components/plan/PlanItemRow.vue'
import { api } from '@/api'
import { humanDate } from '@/api/http'
import { usePlanStore } from '@/stores/plan'

const store = usePlanStore()
const { plan, futureDays, capacityHours, plannedHours, loading, error, notice } =
  storeToRefs(store)

const riskLabel = computed(() => {
  const level = plan.value?.risk_level
  if (level === 'infeasible') return '排不下'
  if (level === 'tight') return '偏紧'
  return ''
})

const remainingDays = computed(() => futureDays.value.slice(0, 7))

async function lock(id: number) {
  await api.lockItem(id)
  await store.load()
}

onMounted(store.load)
</script>

<template>
  <div class="mx-auto max-w-5xl px-8 py-8">
    <header class="mb-6 flex items-end justify-between gap-4">
      <div>
        <p class="text-[11px] tracking-[0.2em] text-mist-400">每日计划</p>
        <h2 class="mt-1 text-2xl font-semibold text-mist-50">{{ humanDate(store.today) }}</h2>
      </div>
      <div class="flex items-center gap-3 text-[11px] text-mist-400">
        <span v-if="plan && plan.version > 0" class="tnum">v{{ plan.version }}</span>
        <button
          class="rounded-lg border border-ink-600 px-3 py-1.5 text-xs text-mist-200 transition hover:bg-ink-800"
          :disabled="loading"
          @click="store.load()"
        >
          刷新
        </button>
        <button
          class="rounded-lg border border-ink-600 px-3 py-1.5 text-xs text-mist-200 transition hover:bg-ink-800"
          :disabled="loading || !plan"
          title="按当前剩余时间重排今天，不动未来"
          @click="store.replanToday()"
        >
          重排今天
        </button>
      </div>
    </header>

    <p
      v-if="error"
      class="mb-4 rounded-xl border border-rose-400/40 bg-rose-400/10 px-4 py-3 text-sm text-rose-400"
    >
      {{ error }}
    </p>

    <p
      v-if="plan && plan.risk_level !== 'ok'"
      class="mb-4 rounded-xl border border-flare-400/40 bg-flare-400/10 px-4 py-3 text-sm text-flare-400"
    >
      <span class="font-medium">风险：{{ riskLabel }}</span>
      <span v-if="plan.advice" class="ml-2 text-flare-400/90">{{ plan.advice }}</span>
    </p>

    <p
      v-if="plan && plan.unconfirmed.length > 0"
      class="mb-4 rounded-xl border border-ink-600 bg-ink-800/60 px-4 py-3 text-sm text-mist-200"
    >
      昨天有 {{ plan.unconfirmed.length }} 项未勾选（视为没做，已回池）：
      <span class="text-mist-400">
        {{ plan.unconfirmed.map((item) => item.title).join('、') }}
      </span>
    </p>

    <CapacityCard
      :capacity-hours="capacityHours"
      :planned-hours="plannedHours"
      @change="store.setCapacity($event)"
    />

    <p v-if="notice" class="mt-3 text-xs text-mint-300">{{ notice }}</p>

    <div class="mt-8 grid gap-8 lg:grid-cols-[minmax(0,1fr)_260px]">
      <section>
        <div class="mb-3 flex items-center justify-between">
          <h3 class="text-sm font-medium text-mist-200">今天做这些</h3>
          <span class="text-[11px] text-mist-400">
            已完成
            {{ plan ? plan.items.filter((i) => i.status === 'done').length : 0 }} /
            {{ plan ? plan.items.length : 0 }}
          </span>
        </div>

        <p v-if="loading && !plan" class="py-10 text-center text-sm text-mist-400">正在排期…</p>

        <ul v-else-if="plan && plan.items.length > 0" class="space-y-2">
          <PlanItemRow
            v-for="item in plan.items"
            :key="item.id ?? item.task_id + item.date"
            :item="item"
            @done="store.completeItem"
            @undo="store.uncompleteItem"
            @lock="lock"
          />
        </ul>

        <div v-else class="rounded-xl border border-dashed border-ink-600 px-6 py-10 text-center">
          <p class="text-sm text-mist-200">今天还没有计划</p>
          <p class="mt-1 text-xs text-mist-400">
            可能是有任务还没填预计耗时，或者今天可用时间设成了 0。
          </p>
          <RouterLink
            to="/tasks"
            class="mt-4 inline-block rounded-lg border border-ink-600 px-4 py-2 text-xs text-mist-200 hover:bg-ink-800"
          >
            去补估时
          </RouterLink>
        </div>
      </section>

      <aside class="space-y-6">
        <section v-if="plan && plan.unplanned.length > 0">
          <h3 class="mb-3 text-sm font-medium text-mist-200">排不进去的</h3>
          <ul class="space-y-1.5">
            <li
              v-for="row in plan.unplanned"
              :key="row.task_id"
              class="flex items-center justify-between rounded-lg px-3 py-2 text-xs text-mist-400"
            >
              <span class="truncate">{{ row.title }}</span>
              <span class="tnum">{{ row.remaining_hours.toFixed(1) }}h · {{ row.reason }}</span>
            </li>
          </ul>
        </section>

        <section v-if="remainingDays.length > 0">
          <h3 class="mb-3 text-sm font-medium text-mist-200">接下来 7 天</h3>
          <div class="space-y-2">
            <div
              v-for="day in remainingDays"
              :key="day.date"
              class="rounded-xl border border-ink-700/70 bg-ink-900/40 px-3 py-2.5"
            >
              <p class="text-[11px] text-mist-400">{{ day.date.slice(5) }}</p>
              <ul v-if="day.items.length > 0" class="mt-1.5 space-y-1">
                <li
                  v-for="row in day.items"
                  :key="row.task_id"
                  class="flex items-center justify-between gap-2 text-xs"
                >
                  <span class="min-w-0 truncate text-mist-200">{{ row.title }}</span>
                  <span class="shrink-0 tnum text-mist-400">{{ row.hours.toFixed(1) }}h</span>
                </li>
              </ul>
              <p v-else class="mt-1 text-xs text-mist-400">暂无安排</p>
            </div>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>
