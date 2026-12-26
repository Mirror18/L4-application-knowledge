<script setup lang="ts">
import { computed } from "vue";
import type { TaskStep } from "../types";

const props = defineProps<{ steps: TaskStep[]; loading?: boolean }>();

const statusStyle: Record<string, string> = {
  pending: "bg-slate-100 text-slate-600",
  running: "bg-sky-100 text-sky-700",
  waiting_approval: "bg-amber-100 text-amber-700",
  completed: "bg-emerald-100 text-emerald-700",
  failed: "bg-rose-100 text-rose-700",
};

const ordered = computed(() =>
  [...props.steps].sort((a, b) => a.step_index - b.step_index),
);

const tree = computed(() => {
  const roots = ordered.value.filter((s) => !s.parent_step_id);
  const children = new Map<string, TaskStep[]>();
  for (const step of ordered.value) {
    if (step.parent_step_id) {
      const list = children.get(step.parent_step_id) || [];
      list.push(step);
      children.set(step.parent_step_id, list);
    }
  }
  const rows: { step: TaskStep; depth: number }[] = [];
  for (const root of roots) {
    rows.push({ step: root, depth: 0 });
    for (const child of children.get(root.step_id) || []) {
      rows.push({ step: child, depth: 1 });
    }
  }
  return rows;
});
</script>

<template>
  <div class="card">
    <div class="mb-3 flex items-center justify-between">
      <h3 class="text-sm font-semibold text-slate-700">执行步骤</h3>
      <span v-if="loading" class="text-xs text-slate-400">加载中…</span>
    </div>
    <div v-if="tree.length === 0" class="text-sm text-slate-400">暂无步骤</div>
    <ol class="space-y-2">
      <li
        v-for="{ step, depth } in tree"
        :key="step.step_id"
        class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2"
        :style="{ marginLeft: `${depth * 20}px` }"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <span class="text-xs font-mono text-slate-400">#{{ step.step_index }}</span>
            <span class="text-sm font-medium text-slate-800">{{ step.step_name }}</span>
            <span class="badge bg-slate-200 text-slate-600">{{ step.step_type }}</span>
          </div>
          <div class="flex items-center gap-2">
            <span class="text-xs text-slate-400">{{ step.latency_ms }} ms</span>
            <span v-if="step.tokens_used" class="text-xs text-slate-400">
              {{ step.tokens_used }} tok
            </span>
            <span class="badge" :class="statusStyle[step.status] || 'bg-slate-100 text-slate-600'">
              {{ step.status }}
            </span>
          </div>
        </div>
        <p
          v-if="step.output_payload && Object.keys(step.output_payload).length"
          class="mt-1 truncate text-xs text-slate-500"
        >
          {{ JSON.stringify(step.output_payload).slice(0, 220) }}
        </p>
      </li>
    </ol>
  </div>
</template>
