<script setup lang="ts">
import { computed, ref } from "vue";
import type { TaskStep } from "../types";
import TaskStatusBadge from "./TaskStatusBadge.vue";

const props = defineProps<{ steps: TaskStep[]; loading?: boolean }>();

const expanded = ref<Record<string, boolean>>({});

/** 按 parent_step_id 递归展平，支持任意深度的子问题树。 */
const tree = computed(() => {
  const ordered = [...props.steps].sort((a, b) => a.step_index - b.step_index);
  const children = new Map<string, TaskStep[]>();
  for (const step of ordered) {
    if (step.parent_step_id) {
      const list = children.get(step.parent_step_id) || [];
      list.push(step);
      children.set(step.parent_step_id, list);
    }
  }
  const rows: { step: TaskStep; depth: number }[] = [];
  const visit = (step: TaskStep, depth: number, seen: Set<string>) => {
    if (seen.has(step.step_id)) return;
    seen.add(step.step_id);
    rows.push({ step, depth });
    for (const child of children.get(step.step_id) || []) {
      visit(child, depth + 1, seen);
    }
  };
  const seen = new Set<string>();
  for (const root of ordered.filter((s) => !s.parent_step_id || !ordered.some((o) => o.step_id === s.parent_step_id))) {
    visit(root, 0, seen);
  }
  for (const step of ordered) {
    if (!seen.has(step.step_id)) visit(step, 0, seen);
  }
  return rows;
});

const doneCount = computed(
  () => props.steps.filter((s) => s.status === "completed").length,
);
</script>

<template>
  <div class="card">
    <div class="mb-3 flex items-center justify-between">
      <div class="flex items-center gap-2">
        <h3 class="text-sm font-semibold text-ink-strong">执行步骤</h3>
        <span v-if="steps.length" class="badge bg-slate-100 text-slate-500">
          {{ doneCount }}/{{ steps.length }}
        </span>
      </div>
      <span v-if="loading" class="text-xs text-ink-faint">加载中…</span>
    </div>

    <div v-if="tree.length === 0" class="empty-state">
      <span>暂无步骤，提交任务后这里会实时显示执行进度</span>
    </div>

    <ol v-else class="space-y-2">
      <li
        v-for="{ step, depth } in tree"
        :key="step.step_id"
        class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2"
        :style="{ marginLeft: `${Math.min(depth, 3) * 18}px` }"
      >
        <button
          type="button"
          class="flex w-full flex-wrap items-center justify-between gap-2 text-left"
          @click="expanded[step.step_id] = !expanded[step.step_id]"
        >
          <div class="flex items-center gap-2">
            <span class="text-xs font-mono text-ink-faint">#{{ step.step_index }}</span>
            <span class="text-sm font-medium text-ink-strong">{{ step.step_name }}</span>
            <span class="badge bg-slate-200 text-slate-600">{{ step.step_type }}</span>
          </div>
          <div class="flex items-center gap-2">
            <span v-if="step.latency_ms" class="text-xs text-ink-faint">{{ step.latency_ms }} ms</span>
            <span v-if="step.tokens_used" class="text-xs text-ink-faint">{{ step.tokens_used }} tok</span>
            <TaskStatusBadge :status="step.status" />
          </div>
        </button>
        <p
          v-if="step.output_payload && Object.keys(step.output_payload).length && !expanded[step.step_id]"
          class="mt-1 truncate text-xs text-ink-muted"
        >
          {{ JSON.stringify(step.output_payload).slice(0, 220) }}
        </p>
        <pre
          v-if="expanded[step.step_id]"
          class="code-block mt-2 max-h-60 whitespace-pre-wrap"
        >{{ JSON.stringify({ input: step.input_payload, output: step.output_payload }, null, 2) }}</pre>
      </li>
    </ol>
  </div>
</template>
