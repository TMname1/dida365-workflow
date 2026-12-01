import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api } from '@/api'
import { ApiError, todayIso } from '@/api/http'
import type { FutureDay, Plan } from '@/api/types'

export const usePlanStore = defineStore('plan', () => {
  const plan = ref<Plan | null>(null)
  const futureDays = ref<FutureDay[]>([])
  const capacityHours = ref(3)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const notice = ref<string | null>(null)

  const today = computed(() => plan.value?.date ?? todayIso())
  const plannedHours = computed(() => plan.value?.planned_hours ?? 0)
  const ratio = computed(() =>
    capacityHours.value > 0 ? Math.min(1, plannedHours.value / capacityHours.value) : 0,
  )

  function fail(err: unknown) {
    if (err instanceof ApiError) {
      error.value = err.code === 'not_configured' ? '尚未完成滴答授权，去设置页连接' : err.message
    } else {
      error.value = '无法连接后端，确认 uvicorn 已启动'
    }
  }

  async function load() {
    loading.value = true
    error.value = null
    try {
      const rows = await api.capacity(todayIso(), todayIso())
      capacityHours.value = rows[0]?.hours ?? 3
      plan.value = await api.planToday()
      if ((plan.value?.version ?? 0) === 0) {
        plan.value = await api.regenerate('all')
      }
      futureDays.value = await api.future()
    } catch (err) {
      fail(err)
    } finally {
      loading.value = false
    }
  }

  async function setCapacity(hours: number) {
    capacityHours.value = hours
    try {
      await api.setCapacity(todayIso(), Math.round(hours * 60))
      plan.value = await api.regenerate('all')
      notice.value = null
    } catch (err) {
      fail(err)
    }
  }

  async function replanToday() {
    loading.value = true
    try {
      plan.value = await api.regenerate('today', true)
      notice.value = `已按剩余 ${capacityHours.value}h 重排今天`
    } catch (err) {
      fail(err)
    } finally {
      loading.value = false
    }
  }

  async function completeItem(id: number) {
    try {
      await api.setItemStatus(id, 'done')
      plan.value = await api.regenerate('all')
      futureDays.value = await api.future()
    } catch (err) {
      fail(err)
    }
  }

  async function uncompleteItem(id: number) {
    try {
      await api.setItemStatus(id, 'planned')
      plan.value = await api.regenerate('all')
      futureDays.value = await api.future()
    } catch (err) {
      fail(err)
    }
  }

  return {
    plan,
    futureDays,
    capacityHours,
    loading,
    error,
    notice,
    today,
    plannedHours,
    ratio,
    load,
    setCapacity,
    replanToday,
    completeItem,
    uncompleteItem,
  }
})
