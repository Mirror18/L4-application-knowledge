<script setup lang="ts">
import { computed } from "vue";
import type { TaskSession } from "../types";
import MarkdownView from "./MarkdownView.vue";
import TaskStatusBadge from "./TaskStatusBadge.vue";

const props = defineProps<{
  session: TaskSession;
  reportUrl?: string | null;
  title?: string;
}>();

const emit = defineEmits<{
  (e: "cancel"): void;
}>();

const canCancel = computed(() =>
  ["pending", "running", "waiting_approval"].includes(props.session.task?.status || ""),
);

const connectionText: Record<string, string> = {
  idle: "待连接",
  sse: "SSE 实时",
  polling: "轮询回退",
  closed: "已结束",
};
</script>

<template>
  <div v-if="session.task || session.error" class="card mt-4">
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-2">
        <h3 v-if="title" class="text-sm font-semibold text-ink-strong">{{ title }}</h3>
        <TaskStatusBadge v-if="!title" :status="session.task?.status || 'failed'" />
        <span v-if="session.task" class="text-xs text-ink-faint">task {{ session.task.id }}</span>
        <span v-if="session.task" class="text-xs text-ink-faint">trace {{ session.task.trace_id }}</span>
        <span v-if="session.task?.citations.length" class="text-xs text-ink-muted">
          引用 {{ session.task.citations.length }} 条
        </span>
        <span
          v-if="session.connection !== 'idle'"
          class="badge bg-slate-100 text-slate-500"
          title="事件流连接模式"
        >
          {{ connectionText[session.connection] || session.connection }}
        </span>
      </div>
      <div class="flex items-center gap-2">
        <a
          v-if="reportUrl && session.task?.status === 'completed'"
          :href="reportUrl"
          target="_blank"
          rel="noreferrer"
          class="text-xs text-brand-600 hover:underline"
        >
          导出 Markdown 报告
        </a>
        <button v-if="canCancel" class="btn-ghost text-xs text-rose-600" @click="emit('cancel')">
          取消任务
        </button>
      </div>
    </div>

    <div
      v-if="session.error"
      role="alert"
      class="mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700"
    >
      {{ session.error }}
    </div>

    <div v-if="session.task?.output_result" class="panel">
      <div v-if="title" class="mb-2 flex flex-wrap items-center justify-between gap-2">
        <span class="text-xs font-semibold uppercase tracking-wide text-ink-muted">{{ title }}</span>
      </div>
      <MarkdownView :text="session.task.output_result" />
    </div>
    <div v-else-if="session.loading" class="empty-state">
      <span class="animate-pulse">任务执行中，正在接收实时步骤与证据…</span>
    </div>
    <div v-else-if="!session.error" class="empty-state">
      任务已完成，但没有文本输出。
    </div>
  </div>
</template>
