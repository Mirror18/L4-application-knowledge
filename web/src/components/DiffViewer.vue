<script setup lang="ts">
import { computed, ref } from "vue";
import type { DiffPatch } from "../types";

const props = defineProps<{ patches: DiffPatch[]; busy?: boolean }>();
const emit = defineEmits<{
  (e: "review", payload: { taskId: string; action: "approve" | "reject"; comment: string }): void;
}>();

const comments = ref<Record<string, string>>({});
const expanded = ref<Record<string, boolean>>({});

const sandboxStyle: Record<string, string> = {
  passed: "bg-emerald-100 text-emerald-700",
  failed: "bg-rose-100 text-rose-700",
  skipped: "bg-slate-100 text-slate-600",
  pending: "bg-amber-100 text-amber-700",
};

const reviewStyle: Record<string, string> = {
  pending: "bg-amber-100 text-amber-700",
  approved: "bg-emerald-100 text-emerald-700",
  rejected: "bg-rose-100 text-rose-700",
};

type DiffRow = { line: string; cls: string };
function diffLines(diff: string): DiffRow[] {
  return (diff || "").split("\n").map((line) => {
    let cls = "text-slate-300";
    if (line.startsWith("+") && !line.startsWith("+++")) cls = "text-emerald-300";
    else if (line.startsWith("-") && !line.startsWith("---")) cls = "text-rose-300";
    else if (line.startsWith("@@")) cls = "text-sky-300";
    return { line, cls };
  });
}

function stats(diff: string) {
  const rows = diffLines(diff);
  return {
    added: rows.filter((r) => r.cls === "text-emerald-300").length,
    removed: rows.filter((r) => r.cls === "text-rose-300").length,
    preview: rows.filter((r) => r.cls !== "text-slate-300").slice(0, 4),
  };
}
</script>

<template>
  <div class="card mt-4">
    <div class="mb-3 flex items-center justify-between">
      <h3 class="text-sm font-semibold text-ink-strong">代码补丁与人工审批</h3>
      <span class="text-xs text-ink-faint">{{ patches.length }} 个补丁</span>
    </div>

    <div v-if="patches.length === 0" class="empty-state">
      <span>暂无补丁，提交 Coding 任务后将在此展示 Unified Diff 与沙箱结果</span>
    </div>

    <div v-for="patch in patches" :key="patch.id" class="mb-4 rounded-lg border border-slate-200 last:mb-0">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3 py-2">
        <div class="flex flex-wrap items-center gap-2">
          <span class="font-mono text-sm text-ink-strong">{{ patch.file_path }}</span>
          <span class="badge font-mono text-[11px]">
            <span class="text-emerald-600">+{{ stats(patch.unified_diff).added }}</span>
            <span class="text-rose-600">-{{ stats(patch.unified_diff).removed }}</span>
          </span>
          <span class="badge" :class="sandboxStyle[patch.sandbox_status] || 'bg-slate-100'">
            沙箱 {{ patch.sandbox_status }}
          </span>
          <span class="badge" :class="reviewStyle[patch.review_status] || 'bg-slate-100'">
            审批 {{ patch.review_status }}
          </span>
          <span v-if="patch.retry_count" class="text-xs text-ink-faint">
            重试 {{ patch.retry_count }} 轮
          </span>
        </div>
        <button
          type="button"
          class="text-xs text-brand-600 hover:underline"
          @click="expanded[patch.id] = !expanded[patch.id]"
        >
          {{ expanded[patch.id] ? "收起 Diff" : "展开 Diff" }}
        </button>
      </div>

      <div v-if="!expanded[patch.id]" class="bg-code-bg px-3 py-2 font-mono text-xs leading-relaxed">
        <div v-for="(row, idx) in stats(patch.unified_diff).preview" :key="idx" :class="row.cls">
          {{ row.line || " " }}
        </div>
      </div>

      <div v-show="expanded[patch.id]" class="bg-code-bg px-3 py-2 font-mono text-xs leading-relaxed">
        <div v-for="(row, idx) in diffLines(patch.unified_diff)" :key="idx" :class="row.cls">
          {{ row.line || " " }}
        </div>
      </div>

      <div v-if="patch.sandbox_output" class="border-t border-slate-100 px-3 py-2">
        <p class="label">沙箱输出</p>
        <pre class="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-2 font-mono text-xs text-ink-muted">{{ patch.sandbox_output }}</pre>
      </div>

      <div v-if="patch.review_status === 'pending'" class="flex flex-wrap items-center gap-2 border-t border-slate-100 px-3 py-2">
        <input
          v-model="comments[patch.id]"
          class="input flex-1 min-w-[180px]"
          placeholder="审批意见（可选）"
        />
        <button
          class="btn-primary"
          :disabled="busy"
          @click="emit('review', { taskId: patch.task_id, action: 'approve', comment: comments[patch.id] || '' })"
        >
          批准合并
        </button>
        <button
          class="btn-danger"
          :disabled="busy"
          @click="emit('review', { taskId: patch.task_id, action: 'reject', comment: comments[patch.id] || '' })"
        >
          拒绝
        </button>
      </div>
      <div v-else-if="patch.reviewer_comment" class="border-t border-slate-100 px-3 py-2 text-xs text-ink-muted">
        审批意见：{{ patch.reviewer_comment }}
      </div>
    </div>
  </div>
</template>
