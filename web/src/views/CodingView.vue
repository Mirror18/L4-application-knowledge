<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "../api";
import DiffViewer from "../components/DiffViewer.vue";
import StepTimeline from "../components/StepTimeline.vue";
import TaskResultCard from "../components/TaskResultCard.vue";
import {
  cancelCurrentTask,
  notify,
  refreshSpaces,
  reviewPatch,
  startTask,
  store,
} from "../store";

const instruction = ref("");
const filesText = ref("");
const workdir = ref("");
const selectedSpaceIds = ref<string[]>([]);
const requireApproval = ref(true);

const session = () => store.sessions.coding;

function toggleSpace(id: string) {
  if (selectedSpaceIds.value.includes(id)) {
    selectedSpaceIds.value = selectedSpaceIds.value.filter((s) => s !== id);
  } else {
    selectedSpaceIds.value = [...selectedSpaceIds.value, id];
  }
}

async function submit() {
  if (!instruction.value.trim()) {
    notify("请输入修改要求", "warning");
    return;
  }
  await startTask("coding", () =>
    api.codingTask({
      instruction: instruction.value.trim(),
      space_ids: selectedSpaceIds.value,
      files: filesText.value
        .split(/[\n,]/)
        .map((s) => s.trim())
        .filter(Boolean),
      workdir: workdir.value.trim() || undefined,
      require_approval: requireApproval.value,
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
      <h2 class="mb-1 text-lg font-semibold">Coding Agent</h2>
      <p class="mb-4 text-sm text-ink-muted">
        代码检索定位 → 生成 Unified Diff → 沙箱运行测试（失败自动反馈修正）→ 人工审批合并。
      </p>

      <div class="mb-3">
        <p class="label">代码空间</p>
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

      <div v-if="session().files.length" class="mb-3">
        <p class="label">检索命中文件</p>
        <div class="flex flex-wrap gap-1.5">
          <span v-for="file in session().files" :key="file" class="badge bg-slate-100 font-mono text-slate-600">
            {{ file }}
          </span>
        </div>
      </div>

      <div class="mb-3 flex items-center justify-between">
        <label class="flex items-center gap-2 text-sm text-ink-muted">
          <input v-model="requireApproval" type="checkbox" />
          生成补丁后需要人工审批
        </label>
        <button class="btn-primary" :disabled="session().loading" @click="submit">
          {{ session().loading ? "执行中…" : "生成补丁并验证" }}
        </button>
      </div>

      <TaskResultCard
        :session="session()"
        title="执行结果"
        @cancel="cancelCurrentTask('coding')"
      />

      <DiffViewer
        :patches="session().patches"
        :busy="session().reviewBusy"
        @review="(payload) => reviewPatch(payload.taskId, payload.action, payload.comment)"
      />
    </section>

    <aside class="space-y-4">
      <StepTimeline :steps="session().steps" :loading="session().loading" />
      <div class="card">
        <h3 class="mb-2 text-sm font-semibold text-ink-strong">审批说明</h3>
        <p class="text-xs text-ink-muted">
          沙箱测试通过后任务会停在 <code class="rounded bg-amber-100 px-1">waiting_approval</code>，
          由人工点击「批准合并」或「拒绝」。拒绝后任务状态变为 <code class="rounded bg-slate-100 px-1">cancelled</code>。
        </p>
      </div>
    </aside>
  </div>
</template>
