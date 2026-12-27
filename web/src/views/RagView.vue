<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "../api";
import { cancelCurrentTask, notify, refreshSpaces, startTask, store } from "../store";
import StepTimeline from "../components/StepTimeline.vue";
import TaskResultCard from "../components/TaskResultCard.vue";

const query = ref("");
const selectedSpaceIds = ref<string[]>([]);
const topK = ref(5);

const session = () => store.sessions.rag;

function toggleSpace(id: string) {
  if (selectedSpaceIds.value.includes(id)) {
    selectedSpaceIds.value = selectedSpaceIds.value.filter((s) => s !== id);
  } else {
    selectedSpaceIds.value = [...selectedSpaceIds.value, id];
  }
}

async function ask() {
  if (!query.value.trim()) {
    notify("请输入问题", "warning");
    return;
  }
  await startTask("rag", () =>
    api.ragQuery({
      query: query.value.trim(),
      space_ids: selectedSpaceIds.value,
      top_k: topK.value,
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
      <h2 class="mb-1 text-lg font-semibold">多知识空间 RAG 助手</h2>
      <p class="mb-4 text-sm text-ink-muted">
        勾选空间（不选则自动语义路由）→ 混合检索（Dense + BM25）→ 带切片引用的回答。
      </p>

      <div class="mb-3">
        <p class="label">选择知识空间</p>
        <div class="flex flex-wrap gap-2">
          <label
            v-for="space in store.spaces"
            :key="space.id"
            class="flex cursor-pointer items-center gap-2 rounded-lg border px-2.5 py-1.5 text-sm"
            :class="selectedSpaceIds.includes(space.id) ? 'border-brand-500 bg-brand-50' : 'border-slate-200 bg-white'"
          >
            <input
              type="checkbox"
              :checked="selectedSpaceIds.includes(space.id)"
              @change="toggleSpace(space.id)"
            />
            <span class="font-medium">{{ space.name }}</span>
            <span class="badge bg-slate-100 text-ink-muted">{{ space.space_type }}</span>
            <span v-if="space.stats" class="text-xs text-ink-faint">{{ space.stats.chunks }} 切片</span>
          </label>
          <span v-if="store.spaces.length === 0" class="text-sm text-ink-faint">
            暂无空间，请先到「空间管理」创建
          </span>
        </div>
      </div>

      <div class="mb-3 flex gap-2">
        <input v-model="query" class="input" placeholder="例如：退款多久到账？" @keyup.enter="ask" />
        <input v-model.number="topK" type="number" min="1" max="20" class="input w-24" title="top_k" />
        <button class="btn-primary whitespace-nowrap" :disabled="session().loading" @click="ask">
          {{ session().loading ? "检索中…" : "提问" }}
        </button>
      </div>

      <TaskResultCard
        :session="session()"
        title="回答"
        @cancel="cancelCurrentTask('rag')"
      />
    </section>

    <aside class="space-y-4">
      <StepTimeline :steps="session().steps" :loading="session().loading" />
      <div class="card">
        <h3 class="mb-2 text-sm font-semibold text-ink-strong">使用说明</h3>
        <ol class="list-decimal space-y-1 pl-4 text-xs text-ink-muted">
          <li>在「空间管理」创建空间并导入文档。</li>
          <li>勾选一个或多个空间后提问。</li>
          <li>点击回答中的 <span class="citation-badge">[1]</span> 查看原文快照。</li>
          <li>顶部看板实时显示本次与累计 Token、成本，支持任务历史回看。</li>
        </ol>
      </div>
    </aside>
  </div>
</template>
