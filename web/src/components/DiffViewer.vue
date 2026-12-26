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

function diffLines(diff: string) {
  return diff.split("\n").map((line) => {
    let cls = "text-slate-300";
    if (line.startsWith("+") && !line.startsWith("+++")) cls = "text-emerald-300";
    else if (line.startsWith("-") && !line.startsWith("---")) cls = "text-rose-300";
    else if (line.startsWith("@@")) cls = "text-sky-300";
    return { line, cls };
  });
}

const hasPatches = computed(() => props.patches.length > 0);
</script>

<template>
  <div class="card">
    <div class="mb-3 flex items-center justify-between">
      <h3 class="text-sm font-semibold text-slate-700">代码补丁与人工审批</h3>
      <span class="text-xs text-slate-400">{{ patches.length }} 个补丁</span>
    </div>
    <div v-if="!hasPatches" class="text-sm text-slate-400">暂无补丁</div>

    <div v-for="patch in patches" :key="patch.id" class="mb-4 rounded-lg border border-slate-200">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3 py-2">
        <div class="flex items-center gap-2">
          <span class="font-mono text-sm text-slate-800">{{ patch.file_path }}</span>
          <span class="badge" :class="sandboxStyle[patch.sandbox_status] || 'bg-slate-100'">
            沙箱 {{ patch.sandbox_status }}
          </span>
          <span class="badge" :class="reviewStyle[patch.review_status] || 'bg-slate-100'">
            审批 {{ patch.review_status }}
          </span>
          <span v-if="patch.retry_count" class="text-xs text-slate-400">
            重试 {{ patch.retry_count }} 轮
          </span>
        </div>
        <button
          class="text-xs text-indigo-600 hover:underline"
          @click="expanded[patch.id] = !expanded[patch.id]"
        >
          {{ expanded[patch.id] ? "收起" : "展开 Diff" }}
        </button>
      </div>

      <div v-show="expanded[patch.id]" class="bg-slate-900 px-3 py-2 font-mono text-xs leading-relaxed">
        <div v-for="(row, idx) in diffLines(patch.unified_diff)" :key="idx" :class="row.cls">
          {{ row.line || " " }}
        </div>
      </div>

      <div v-if="patch.sandbox_output" class="border-t border-slate-100 px-3 py-2">
        <p class="label">沙箱输出</p>
        <pre class="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-2 font-mono text-xs text-slate-600">{{ patch.sandbox_output }}</pre>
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
      <div v-else-if="patch.reviewer_comment" class="border-t border-slate-100 px-3 py-2 text-xs text-slate-500">
        审批意见：{{ patch.reviewer_comment }}
      </div>
    </div>
  </div>
</template>
