<script setup lang="ts">
import { computed } from "vue";
import type { TaskStatus } from "../types";

const props = defineProps<{ status: TaskStatus | string; label?: string }>();

const style: Record<string, string> = {
  pending: "bg-slate-100 text-slate-600",
  idle: "bg-slate-100 text-slate-600",
  running: "bg-sky-100 text-sky-700",
  waiting_approval: "bg-amber-100 text-amber-700",
  completed: "bg-emerald-100 text-emerald-700",
  failed: "bg-rose-100 text-rose-700",
  cancelled: "bg-slate-100 text-slate-600",
};

const text: Record<string, string> = {
  pending: "等待中",
  running: "执行中",
  waiting_approval: "待人工审批",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

const display = computed(() => props.label || text[props.status] || props.status);
</script>

<template>
  <span class="badge" :class="style[status] || 'bg-slate-100 text-slate-600'">
    <span
      v-if="status === 'running'"
      class="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-sky-500"
    />
    {{ display }}
  </span>
</template>
