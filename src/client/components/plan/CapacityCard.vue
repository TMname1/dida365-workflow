<script setup lang="ts">
import { computed, ref, watch } from 'vue'

const props = defineProps<{
  capacityHours: number
  plannedHours: number
}>()

const emit = defineEmits<{ change: [hours: number] }>()

const draft = ref(props.capacityHours)
watch(
  () => props.capacityHours,
  (value) => {
    draft.value = value
  },
)

const presets = [1, 2, 3, 4, 6]
const percent = computed(() => {
  if (props.capacityHours <= 0) return 0
  return Math.min(100, Math.round((props.plannedHours / props.capacityHours) * 100))
})
const over = computed(() => props.plannedHours > props.capacityHours + 0.001)

function commit(hours: number) {
  draft.value = hours
  emit('change', hours)
}
</script>

<template>
  <section class="rounded-2xl border border-ink-700/70 bg-ink-900/60 p-6">
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <p class="text-[11px] tracking-[0.2em] text-mist-400">计划 / 可用</p>
        <p class="mt-1 text-3xl font-semibold tnum text-mist-50">
          {{ plannedHours.toFixed(1) }}
          <span class="text-lg text-mist-400">/ {{ capacityHours.toFixed(1) }} 小时</span>
        </p>
      </div>
      <div class="flex items-center gap-2">
        <button
          v-for="hours in presets"
          :key="hours"
          class="rounded-lg border px-3 py-1.5 text-xs transition"
          :class="
            capacityHours === hours
              ? 'border-mint-400/60 bg-mint-400/10 text-mint-300'
              : 'border-ink-600 text-mist-200 hover:border-ink-600/80 hover:bg-ink-800'
          "
          @click="commit(hours)"
        >
          {{ hours }}h
        </button>
      </div>
    </div>

    <div class="mt-5 h-2 w-full overflow-hidden rounded-full bg-ink-800">
      <div
        class="h-full rounded-full transition-all"
        :class="over ? 'bg-rose-400' : 'bg-mint-400'"
        :style="{ width: `${Math.min(100, percent)}%` }"
      />
    </div>

    <div class="mt-5 flex items-center gap-4">
      <input
        v-model.number="draft"
        type="range"
        min="0"
        max="12"
        step="0.5"
        class="h-1.5 flex-1 cursor-pointer appearance-none rounded-full bg-ink-700"
        @change="emit('change', draft)"
      />
      <span class="w-16 text-right text-sm tnum text-mist-200">{{ draft.toFixed(1) }}h</span>
    </div>
    <p class="mt-2 text-[11px] text-mist-400">
      今天还能工作多久？不填就按设置里的默认值算，改完立刻重排。
    </p>
  </section>
</template>
