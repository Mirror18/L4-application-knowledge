<script setup lang="ts">
import { computed } from "vue";
import { costRmb, store } from "../store";

const metrics = computed(() => store.metrics);
</script>

<template>
  <div class="flex flex-wrap items-center gap-4 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm shadow-sm">
    <div class="flex items-center gap-1.5">
      <span class="text-slate-400">LLM 调用</span>
      <span class="font-semibold text-slate-800">{{ metrics.llm_calls }}</span>
    </div>
    <div class="flex items-center gap-1.5">
      <span class="text-slate-400">Prompt</span>
      <span class="font-semibold text-slate-800">{{ metrics.input_tokens }}</span>
    </div>
    <div class="flex items-center gap-1.5">
      <span class="text-slate-400">Completion</span>
      <span class="font-semibold text-slate-800">{{ metrics.output_tokens }}</span>
    </div>
    <div class="flex items-center gap-1.5">
      <span class="text-slate-400">Tokens</span>
      <span class="font-semibold text-indigo-700">{{ metrics.total_tokens }}</span>
    </div>
    <div class="flex items-center gap-1.5">
      <span class="text-slate-400">成本</span>
      <span class="font-semibold text-emerald-700">
        ${{ metrics.total_cost_usd.toFixed(6) }}
        <span class="text-xs text-slate-400">/ ¥{{ costRmb.toFixed(4) }}</span>
      </span>
    </div>
    <div v-if="metrics.latency_ms !== undefined" class="flex items-center gap-1.5">
      <span class="text-slate-400">最近耗时</span>
      <span class="font-semibold text-slate-800">{{ metrics.latency_ms }} ms</span>
    </div>
  </div>
</template>
