<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api } from "../api";
import StepTimeline from "../components/StepTimeline.vue";
import TaskResultCard from "../components/TaskResultCard.vue";
import { cancelCurrentTask, notify, refreshSpaces, startTask, store } from "../store";

const topic = ref("");
const maxSubquestions = ref(4);
const snapshotSpaceId = ref("");

const session = () => store.sessions.research;
const reportUrl = computed(() =>
  session().task?.status === "completed" ? api.reportUrl(session().task!.id) : null,
);

async function research() {
  if (!topic.value.trim()) {
    notify("请输入研究主题", "warning");
    return;
  }
  await startTask("research", () =>
    api.researchTask({
      topic: topic.value.trim(),
      max_subquestions: maxSubquestions.value,
      snapshot_space_id: snapshotSpaceId.value || null,
      async_mode: true,
    }),
  );
}

onMounted(() => {
  if (store.spaces.length === 0) void refreshSpaces();
});
</script>

<template>
  <div class="grid gap-4 lg:grid-cols-3">
    <section class="card lg:col-span-2">
      <h2 class="mb-1 text-lg font-semibold">Deep Research Agent</h2>
      <p class="mb-4 text-sm text-ink-muted">
        输入主题 → 子问题树分解 → 网页/快照检索抓取 → 证据交叉验证 → 带真实来源引用的长报告。
      </p>

      <div class="mb-3 flex gap-2">
        <input
          v-model="topic"
          class="input"
          placeholder="例如：检索增强生成（RAG）技术综述"
          @keyup.enter="research"
        />
        <button class="btn-primary whitespace-nowrap" :disabled="session().loading" @click="research">
          {{ session().loading ? "研究中…" : "开始研究" }}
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

      <div v-if="session().subquestions.length" class="mb-3">
        <p class="label">子问题树</p>
        <ul class="space-y-1">
          <li
            v-for="(q, idx) in session().subquestions"
            :key="idx"
            class="panel text-sm text-ink-strong"
          >
            <span class="mr-1 text-xs font-mono text-ink-faint">Q{{ idx + 1 }}</span>{{ q }}
          </li>
        </ul>
      </div>

      <TaskResultCard
        :session="session()"
        :report-url="reportUrl"
        title="研究报告"
        @cancel="cancelCurrentTask('research')"
      />
    </section>

    <aside class="space-y-4">
      <StepTimeline :steps="session().steps" :loading="session().loading" />
      <div class="card">
        <h3 class="mb-2 text-sm font-semibold text-ink-strong">检索来源</h3>
        <p class="text-xs text-ink-muted">
          默认「auto」模式：先尝试 DuckDuckGo 联网搜索并抓取网页正文，失败或为空则回退本地
          <code class="rounded bg-slate-100 px-1">web_snapshot</code> 空间。
        </p>
      </div>
    </aside>
  </div>
</template>
