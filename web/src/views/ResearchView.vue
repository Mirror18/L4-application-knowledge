<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api, subscribeTaskEvents } from "../api";
import MarkdownView from "../components/MarkdownView.vue";
import StepTimeline from "../components/StepTimeline.vue";
import { addEvidenceEvent, applyMetrics, notify, refreshSpaces, setTask, store } from "../store";
import type { TaskStep } from "../types";

const topic = ref("");
const maxSubquestions = ref(4);
const snapshotSpaceId = ref("");
const loading = ref(false);
const steps = ref<TaskStep[]>([]);
const subquestions = ref<string[]>([]);
const reportUrl = ref<string | null>(null);

async function research() {
  if (!topic.value.trim()) {
    notify("请输入研究主题");
    return;
  }
  loading.value = true;
  steps.value = [];
  subquestions.value = [];
  reportUrl.value = null;
  try {
    const accepted = await api.researchTask({
      topic: topic.value.trim(),
      max_subquestions: maxSubquestions.value,
      snapshot_space_id: snapshotSpaceId.value || null,
      async_mode: true,
    });
    const taskId = accepted.id || (accepted as any).task_id;
    subscribeTaskEvents(taskId, {
      onEvent(event) {
        if (event.event === "metrics") applyMetrics(event.data);
        if (event.event === "evidence") addEvidenceEvent(event.data);
        if (event.event === "subquestions") subquestions.value = event.data.sub_questions || [];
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
    notify(`研究任务失败: ${error}`);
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
    if (task.status === "completed") reportUrl.value = api.reportUrl(taskId);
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
      <h2 class="mb-1 text-lg font-semibold">Deep Research Agent</h2>
      <p class="mb-4 text-sm text-slate-500">
        输入主题 → 子问题树分解 → 网页/快照检索抓取 → 证据交叉验证 → 带真实来源引用的长报告。
      </p>

      <div class="mb-3 flex gap-2">
        <input
          v-model="topic"
          class="input"
          placeholder="例如：检索增强生成（RAG）技术综述"
          @keyup.enter="research"
        />
        <button class="btn-primary whitespace-nowrap" :disabled="loading" @click="research">
          {{ loading ? "研究中…" : "开始研究" }}
        </button>
      </div>

      <div class="mb-4 grid gap-3 sm:grid-cols-2">
        <div>
          <p class="label">子问题数量</p>
          <input v-model.number="maxSubquestions" type="number" min="1" max="6" class="input" />
        </div>
        <div>
          <p class="label">网页快照沉淀空间（可选）</p>
          <select v-model="snapshotSpaceId" class="input">
            <option value="">不沉淀</option>
            <option v-for="space in store.spaces" :key="space.id" :value="space.id">
              {{ space.name }} ({{ space.space_type }})
            </option>
          </select>
        </div>
      </div>

      <div v-if="subquestions.length" class="mb-3">
        <p class="label">子问题树</p>
        <ul class="space-y-1">
          <li
            v-for="(q, idx) in subquestions"
            :key="idx"
            class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-sm text-slate-700"
          >
            <span class="mr-1 text-xs font-mono text-slate-400">Q{{ idx + 1 }}</span>{{ q }}
          </li>
        </ul>
      </div>

      <div v-if="store.task" class="mt-4">
        <div class="mb-2 flex flex-wrap items-center gap-2">
          <span class="badge" :class="store.task.status === 'completed' ? 'bg-emerald-100 text-emerald-700' : store.task.status === 'failed' ? 'bg-rose-100 text-rose-700' : 'bg-sky-100 text-sky-700'">
            {{ store.task.status }}
          </span>
          <span class="text-xs text-slate-400">task {{ store.task.id }}</span>
          <span v-if="store.task.citations.length" class="text-xs text-slate-500">
            引用 {{ store.task.citations.length }} 条
          </span>
          <a
            v-if="reportUrl"
            :href="reportUrl"
            target="_blank"
            rel="noreferrer"
            class="text-xs text-indigo-600 hover:underline"
          >
            导出 Markdown 报告
          </a>
        </div>
        <div class="rounded-lg border border-slate-200 bg-slate-50 p-4">
          <MarkdownView :text="store.task.output_result || ''" />
        </div>
      </div>
    </section>

    <aside class="space-y-4">
      <StepTimeline :steps="steps" :loading="loading" />
      <div class="card">
        <h3 class="mb-2 text-sm font-semibold text-slate-700">检索来源</h3>
        <p class="text-xs text-slate-500">
          默认「auto」模式：先尝试 DuckDuckGo 联网搜索并抓取网页正文，失败或为空则回退本地
          <code class="rounded bg-slate-100 px-1">web_snapshot</code> 空间。
        </p>
      </div>
    </aside>
  </div>
</template>
