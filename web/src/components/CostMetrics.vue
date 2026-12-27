<script setup lang="ts">
import { computed } from "vue";
import { costRmb, cumulativeRmb, store } from "../store";

const current = computed(() => store.metrics.current);
const cumulative = computed(() => store.metrics.cumulative);
</script>

<template>
  <div class="card flex flex-wrap items-center justify-between gap-3 py-2.5">
    <div class="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
      <span class="text-xs font-semibold uppercase tracking-wide text-ink-faint">本次任务</span>
      <div class="flex items-center gap-1.5">
        <span class="text-ink-muted">LLM 调用</span>
        <span class="font-semibold text-ink-strong">{{ current.llm_calls }}</span>
      </div>
      <div class="flex items-center gap-1.5">
        <span class="text-ink-muted">Prompt</span>
        <span class="font-semibold text-ink-strong">{{ current.input_tokens }}</span>
      </div>
      <div class="flex items-center gap-1.5">
        <span class="text-ink-muted">Completion</span>
        <span class="font-semibold text-ink-strong">{{ current.output_tokens }}</span>
      </div>
      <div class="flex items-center gap-1.5">
        <span class="text-ink-muted">Tokens</span>
        <span class="font-semibold text-brand-700">{{ current.total_tokens }}</span>
      </div>
      <div class="flex items-center gap-1.5">
        <span class="text-ink-muted">成本</span>
        <span class="font-semibold text-emerald-700">
          ${{ current.total_cost_usd.toFixed(6) }}
          <span class="text-xs text-ink-faint">/ ¥{{ costRmb.toFixed(4) }}</span>
        </span>
      </div>
      <div v-if="current.latency_ms !== undefined" class="flex items-center gap-1.5">
        <span class="text-ink-muted">最近耗时</span>
        <span class="font-semibold text-ink-strong">{{ current.latency_ms }} ms</span>
      </div>
    </div>

    <div class="flex items-center gap-3 border-t border-slate-100 pt-2 text-xs text-ink-muted lg:border-l lg:border-t-0 lg:pl-4 lg:pt-0">
      <span>
        会话累计 <strong class="text-ink-strong">{{ cumulative.total_tokens }} tok</strong>
        · ${{ cumulative.total_cost_usd.toFixed(6) }} / ¥{{ cumulativeRmb.toFixed(4) }}
      </span>
      <span class="badge bg-slate-100 text-slate-500">
        汇率 {{ store.systemInfo?.usd_to_rmb_rate ?? 7.2 }}
      </span>
    </div>
  </div>
</template>
