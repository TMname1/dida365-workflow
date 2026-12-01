<script setup lang="ts">
import { computed, ref, watch } from 'vue'

const props = defineProps<{
  capacityHours: number
  plannedHours: number
}>()

const emit = defineEmits<{ change: [hours: number] }>()

const open = ref(false)
const draft = ref(props.capacityHours)

watch(
  () => props.capacityHours,
  (value) => {
    draft.value = value
  },
)

const percent = computed(() => {
  if (props.capacityHours <= 0) return 0
  return Math.min(100, Math.round((props.plannedHours / props.capacityHours) * 100))
})
const over = computed(() => props.plannedHours > props.capacityHours + 0.001)

function openDialog() {
  draft.value = props.capacityHours
  open.value = true
}

function confirm() {
  open.value = false
  emit('change', draft.value)
}

function cancel() {
  open.value = false
  draft.value = props.capacityHours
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
      <button
        class="rounded-lg border border-ink-600 px-3 py-1.5 text-xs text-mist-200 transition hover:border-mint-400/60 hover:bg-ink-800"
        @click="openDialog"
      >
        改变可用时间
      </button>
    </div>

    <div class="mt-5 h-2 w-full overflow-hidden rounded-full bg-ink-800">
      <div
        class="h-full rounded-full transition-all"
        :class="over ? 'bg-rose-400' : 'bg-mint-400'"
        :style="{ width: `${Math.min(100, percent)}%` }"
      />
    </div>

    <p class="mt-3 text-[11px] text-mist-400">
      今天还能工作多久？点「改变可用时间」调整，改完再重排。
    </p>
  </section>

  <!-- 弹窗：滑动条选择，确认/取消 -->
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4"
      @click.self="cancel"
    >
      <div class="w-full max-w-sm rounded-2xl border border-ink-700 bg-ink-900 p-6 shadow-2xl">
        <p class="text-sm font-medium text-mist-50">改变今天的可用时间</p>
        <p class="mt-1 text-xs text-mist-400">拖动滑条选择，确定后立即按新容量重排。</p>

        <div class="mt-6 flex items-center gap-4">
          <input
            v-model.number="draft"
            type="range"
            min="0"
            max="12"
            step="0.5"
            class="h-1.5 flex-1 cursor-pointer appearance-none rounded-full bg-ink-700 accent-mint-400"
          />
          <span class="w-16 text-right text-lg tnum text-mint-300">{{ draft.toFixed(1) }}h</span>
        </div>

        <div class="mt-6 flex justify-end gap-2">
          <button
            class="rounded-lg border border-ink-600 px-4 py-2 text-xs text-mist-200 transition hover:bg-ink-800"
            @click="cancel"
          >
            取消
          </button>
          <button
            class="rounded-lg border border-mint-400/60 bg-mint-400/10 px-4 py-2 text-xs text-mint-300 transition hover:bg-mint-400/20"
            @click="confirm"
          >
            确认
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
