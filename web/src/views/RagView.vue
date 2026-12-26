<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api, subscribeTaskEvents } from "../api";
import MarkdownView from "../components/MarkdownView.vue";
import StepTimeline from "../components/StepTimeline.vue";
import { addEvidenceEvent, applyMetrics, notify, refreshSpaces, setTask, store } from "../store";
import type { TaskStep } from "../types";

const query = ref("");
const selectedSpaceIds = ref<string[]>([]);
const topK = ref(5);
const loading = ref(false);
const steps = ref<TaskStep[]>([]);

function toggleSpace(id: string) {
  if (selectedSpaceIds.value.includes(id)) {
    selectedSpaceIds.value = selectedSpaceIds.value.filter((s) => s !== id);
  } else {
    selectedSpaceIds.value = [...selectedSpaceIds.value, id];
  }
}

async function ask() {
  if (!query.value.trim()) {
    notify("请输入问题");
    return;
  }
  loading.value = true;
  steps.value = [];
  try {
    const accepted = await api.ragQuery({
      query: query.value.trim(),
      space_ids: selectedSpaceIds.value,
      top_k: topK.value,
      async_mode: true,
    });
    const taskId = accepted.task_id || accepted.id;
    subscribeTaskEvents(taskId, {
      onEvent(event) {
        if (event.event === "metrics") applyMetrics(event.data);
        if (event.event === "evidence") addEvidenceEvent(event.data);
        if (event.event === "step") void loadSteps(taskId);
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
    notify(`提问失败: ${error}`);
    loading.value = false;
  }
}

async function loadSteps(taskId: string) {
  try {
    const data = await api.getTaskSteps(taskId);
    steps.value = data.steps;
  } catch {
    /* 忽略步骤刷新错误 */
  }
}

async function refreshTask(taskId: string) {
  try {
    const task = await api.getTask(taskId);
    setTask(task);
    await loadSteps(taskId);
    if (task.status === "failed") notify(`任务失败: ${task.error_message || "未知错误"}`);
  } catch (error) {
    notify(`刷新任务失败: ${error}`);
  }
}

onMounted(() => {
  if (store.spaces.length === 0) void refreshSpaces();
});
</script>

<template>
  <div class="grid gap-4 lg:grid-cols-3">
    <section class="card lg:col-span-2">
      <h2 class="mb-1 text-lg font-semibold">多知识空间 RAG 助手</h2>
      <p class="mb-4 text-sm text-slate-500">
        勾选空间（不选则自动语义路由）→ 混合检索（Dense + BM25）→ 带切片引用的回答。
      </p>

      <div class="mb-3">
        <p class="label">选择知识空间</p>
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
            <span v-if="space.stats" class="text-xs text-slate-400">{{ space.stats.chunks }} 切片</span>
          </label>
          <span v-if="store.spaces.length === 0" class="text-sm text-slate-400">
            暂无空间，请先到「空间管理」创建
          </span>
        </div>
      </div>

      <div class="mb-3 flex gap-2">
        <input v-model="query" class="input" placeholder="例如：退款多久到账？" @keyup.enter="ask" />
        <input v-model.number="topK" type="number" min="1" max="20" class="input w-24" title="top_k" />
        <button class="btn-primary whitespace-nowrap" :disabled="loading" @click="ask">
          {{ loading ? "检索中…" : "提问" }}
        </button>
      </div>

      <div v-if="store.task" class="mt-4">
        <div class="mb-2 flex flex-wrap items-center gap-2">
          <span class="badge" :class="store.task.status === 'completed' ? 'bg-emerald-100 text-emerald-700' : store.task.status === 'failed' ? 'bg-rose-100 text-rose-700' : 'bg-sky-100 text-sky-700'">
            {{ store.task.status }}
          </span>
          <span class="text-xs text-slate-400">task {{ store.task.id }}</span>
          <span class="text-xs text-slate-400">trace {{ store.task.trace_id }}</span>
          <span v-if="store.task.citations.length" class="text-xs text-slate-500">
            引用 {{ store.task.citations.length }} 条
          </span>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 p-4">
          <MarkdownView :text="store.task.output_result || ''" />
        </div>
      </div>
    </section>

    <aside class="space-y-4">
      <StepTimeline :steps="steps" :loading="loading" />
      <div class="card">
        <h3 class="mb-2 text-sm font-semibold text-slate-700">使用说明</h3>
        <ol class="list-decimal space-y-1 pl-4 text-xs text-slate-500">
          <li>在「空间管理」创建空间并导入文档。</li>
          <li>勾选一个或多个空间后提问。</li>
          <li>点击回答中的 <span class="citation-badge">[1]</span> 查看原文快照。</li>
          <li>右上角看板实时显示 Token 与成本。</li>
        </ol>
      </div>
    </aside>
  </div>
</template>
