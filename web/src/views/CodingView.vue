<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api, subscribeTaskEvents } from "../api";
import DiffViewer from "../components/DiffViewer.vue";
import MarkdownView from "../components/MarkdownView.vue";
import StepTimeline from "../components/StepTimeline.vue";
import { addEvidenceEvent, applyMetrics, notify, refreshSpaces, setTask, store } from "../store";
import type { DiffPatch, TaskStep } from "../types";

const instruction = ref("");
const filesText = ref("");
const workdir = ref("");
const selectedSpaceIds = ref<string[]>([]);
const requireApproval = ref(true);
const loading = ref(false);
const reviewing = ref(false);
const steps = ref<TaskStep[]>([]);
const patches = ref<DiffPatch[]>([]);

function toggleSpace(id: string) {
  if (selectedSpaceIds.value.includes(id)) {
    selectedSpaceIds.value = selectedSpaceIds.value.filter((s) => s !== id);
  } else {
    selectedSpaceIds.value = [...selectedSpaceIds.value, id];
  }
}

async function submit() {
  if (!instruction.value.trim()) {
    notify("请输入修改要求");
    return;
  }
  loading.value = true;
  steps.value = [];
  patches.value = [];
  try {
    const accepted = await api.codingTask({
      instruction: instruction.value.trim(),
      space_ids: selectedSpaceIds.value,
      files: filesText.value
        .split(/[\n,]/)
        .map((s) => s.trim())
        .filter(Boolean),
      workdir: workdir.value.trim() || undefined,
      require_approval: requireApproval.value,
      async_mode: true,
    });
    const taskId = accepted.id || (accepted as any).task_id;
    subscribeTaskEvents(taskId, {
      onEvent(event) {
        if (event.event === "metrics") applyMetrics(event.data);
        if (event.event === "evidence") addEvidenceEvent(event.data);
        if (event.event === "step") void loadSteps(taskId);
        if (event.event === "approval") {
          // 任务挂起等待人工审批：流不会关闭，此处结束 loading 并刷新终态
          loading.value = false;
        }
        if (event.event === "task" && event.data.status === "waiting_approval") {
          loading.value = false;
          void refreshTask(taskId);
        }
        if (event.event === "approval_result" || event.event === "done") {
          loading.value = false;
          void refreshTask(taskId);
        }
      },
      async onDone() {
        loading.value = false;
        await refreshTask(taskId);
      },
      onError(message) {
        notify(`事件流错误: ${message}`);
      },
    });
  } catch (error) {
    notify(`提交失败: ${error}`);
    loading.value = false;
  }
}

async function loadSteps(taskId: string) {
  try {
    const data = await api.getTaskSteps(taskId);
    steps.value = data.steps;
  } catch {
    /* 忽略 */
  }
}

async function refreshTask(taskId: string) {
  try {
    const task = await api.getTask(taskId);
    setTask(task);
    await loadSteps(taskId);
    if (task.app_type === "coding") {
      const result = await api.listPatches(taskId);
      patches.value = result.patches;
    }
    if (task.status === "failed") notify(`任务失败: ${task.error_message || "未知错误"}`);
  } catch (error) {
    notify(`刷新任务失败: ${error}`);
  }
}

async function handleReview(payload: { taskId: string; action: "approve" | "reject"; comment: string }) {
  reviewing.value = true;
  try {
    await api.reviewTask(payload.taskId, payload.action, payload.comment);
    notify(payload.action === "approve" ? "已批准合并" : "已拒绝补丁");
    await refreshTask(payload.taskId);
  } catch (error) {
    notify(`审批失败: ${error}`);
  } finally {
    reviewing.value = false;
  }
}

onMounted(() => {
  if (store.spaces.length === 0) void refreshSpaces();
});
</script>

<template>
  <div class="grid gap-4 lg:grid-cols-3">
    <section class="card lg:col-span-2">
      <h2 class="mb-1 text-lg font-semibold">Coding Agent</h2>
      <p class="mb-4 text-sm text-slate-500">
        代码检索定位 → 生成 Unified Diff → 沙箱运行测试（失败自动反馈修正）→ 人工审批合并。
      </p>

      <div class="mb-3">
        <p class="label">代码空间</p>
        <div class="flex flex-wrap gap-2">
          <label
            v-for="space in store.spaces"
            :key="space.id"
            class="flex cursor-pointer items-center gap-2 rounded-lg border px-2.5 py-1.5 text-sm"
            :class="selectedSpaceIds.includes(space.id) ? 'border-indigo-400 bg-indigo-50' : 'border-slate-200 bg-white'"
          >
            <input
              type="checkbox"
              :checked="selectedSpaceIds.includes(space.id)"
              @change="toggleSpace(space.id)"
            />
            <span class="font-medium">{{ space.name }}</span>
            <span class="badge bg-slate-100 text-slate-500">{{ space.space_type }}</span>
          </label>
        </div>
      </div>

      <div class="mb-3">
        <p class="label">修改要求</p>
        <textarea
          v-model="instruction"
          rows="3"
          class="input"
          placeholder="例如：修复 app/discount.py 中折扣计算方向写反的问题：将 `price * (1 + rate)` 改为 `price * (1 - rate)`"
        />
      </div>

      <div class="mb-3 grid gap-3 sm:grid-cols-2">
        <div>
          <p class="label">指定文件（可选，逗号/换行分隔）</p>
          <input v-model="filesText" class="input" placeholder="app/discount.py" />
        </div>
        <div>
          <p class="label">沙箱工作目录（可选）</p>
          <input v-model="workdir" class="input" placeholder="/path/to/repo" />
        </div>
      </div>

      <div class="mb-3 flex items-center justify-between">
        <label class="flex items-center gap-2 text-sm text-slate-600">
          <input v-model="requireApproval" type="checkbox" />
          生成补丁后需要人工审批
        </label>
        <button class="btn-primary" :disabled="loading" @click="submit">
          {{ loading ? "执行中…" : "生成补丁并验证" }}
        </button>
      </div>

      <div v-if="store.task" class="mt-2">
        <div class="mb-2 flex flex-wrap items-center gap-2">
          <span class="badge" :class="store.task.status === 'waiting_approval' ? 'bg-amber-100 text-amber-700' : store.task.status === 'completed' ? 'bg-emerald-100 text-emerald-700' : store.task.status === 'failed' ? 'bg-rose-100 text-rose-700' : 'bg-sky-100 text-sky-700'">
            {{ store.task.status }}
          </span>
          <span class="text-xs text-slate-400">task {{ store.task.id }}</span>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 p-4">
          <MarkdownView :text="store.task.output_result || ''" />
        </div>
      </div>

      <div class="mt-4">
        <DiffViewer :patches="patches" :busy="reviewing" @review="handleReview" />
      </div>
    </section>

    <aside class="space-y-4">
      <StepTimeline :steps="steps" :loading="loading" />
      <div class="card">
        <h3 class="mb-2 text-sm font-semibold text-slate-700">审批说明</h3>
        <p class="text-xs text-slate-500">
          沙箱测试通过后任务会停在 <code class="rounded bg-amber-100 px-1">waiting_approval</code>，
          由人工点击「批准合并」或「拒绝」。拒绝后任务状态变为 <code class="rounded bg-slate-100 px-1">cancelled</code>。
        </p>
      </div>
    </aside>
  </div>
</template>
