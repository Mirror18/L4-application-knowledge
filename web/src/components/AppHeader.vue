<script setup lang="ts">
import { computed } from "vue";
import { loadRecentTasks, loadTask, setActiveTab, store } from "../store";
import TaskStatusBadge from "./TaskStatusBadge.vue";
import type { TabKey } from "../types";

const tabs: { key: TabKey; label: string; hint: string }[] = [
  { key: "research", label: "Deep Research", hint: "子问题树 · 抓取 · 长报告" },
  { key: "coding", label: "Coding Agent", hint: "Diff · 沙箱测试 · 审批" },
  { key: "rag", label: "Multi-Space RAG", hint: "多空间 · 混检 · 引用问答" },
  { key: "spaces", label: "空间管理", hint: "导入文档 · 挂载代码" },
];

const downstreamLabel = computed(() => {
  const d = store.downstream as Record<string, { status?: string }> | null;
  if (!d) return null;
  return ["l1", "l2", "l3"]
    .map((k) => `${k.toUpperCase()} ${d[k]?.status || "unknown"}`)
    .join(" · ");
});

function openRecent() {
  if (!store.ui.recentTasksOpen) void loadRecentTasks();
  store.ui.recentTasksOpen = !store.ui.recentTasksOpen;
}
</script>

<template>
  <header class="border-b border-slate-200 bg-white">
    <div class="mx-auto max-w-7xl px-4 py-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 class="text-xl font-bold text-ink-strong">
            AICoding L4 · 统一应用工作台
          </h1>
          <p class="text-xs text-ink-muted">
            Deep Research · Coding Agent · Multi-Space RAG ｜ Kernel-Profile 统一内核
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2 text-xs">
          <span
            v-if="store.systemInfo"
            class="badge"
            :class="store.systemInfo.llm_mode === 'mock' ? 'bg-amber-100 text-amber-700' : 'bg-emerald-100 text-emerald-700'"
          >
            模型模式 {{ store.systemInfo.llm_mode }}
          </span>
          <span v-if="store.systemInfo" class="badge bg-slate-100 text-slate-600">
            默认模型 {{ store.systemInfo.default_model }}
          </span>
          <span v-if="store.systemInfo" class="badge bg-slate-100 text-slate-600">
            检索 {{ store.systemInfo.search_provider }}
          </span>
          <span
            v-if="downstreamLabel"
            class="badge bg-slate-100 text-slate-500"
            :title="downstreamLabel"
          >
            下游 {{ downstreamLabel }}
          </span>
          <button class="btn-secondary py-1 text-xs" @click="openRecent">
            任务历史
          </button>
        </div>
      </div>

      <nav class="mt-4 flex flex-wrap gap-2" aria-label="应用切换">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          type="button"
          class="rounded-lg px-3 py-2 text-left text-sm transition"
          :class="store.ui.activeTab === tab.key ? 'bg-brand-600 text-white shadow-sm' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'"
          :aria-current="store.ui.activeTab === tab.key ? 'page' : undefined"
          @click="setActiveTab(tab.key)"
        >
          <span class="block font-medium">{{ tab.label }}</span>
          <span
            class="block text-[11px]"
            :class="store.ui.activeTab === tab.key ? 'text-brand-100' : 'text-ink-faint'"
          >
            {{ tab.hint }}
          </span>
        </button>
      </nav>

      <div
        v-if="store.ui.recentTasksOpen"
        class="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3 shadow-sm"
      >
        <div class="mb-2 flex items-center justify-between">
          <h2 class="text-sm font-semibold text-ink-strong">最近任务</h2>
          <button class="btn-ghost py-1 text-xs" @click="store.ui.recentTasksOpen = false">
            收起
          </button>
        </div>
        <div v-if="store.recentTasks.length === 0" class="empty-state">暂无任务记录</div>
        <ul v-else class="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          <li v-for="task in store.recentTasks" :key="task.id">
            <button
              type="button"
              class="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-left hover:border-brand-500"
              @click="loadTask(task.id)"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="truncate text-xs font-medium text-ink-strong">{{ task.title }}</span>
                <TaskStatusBadge :status="task.status" />
              </div>
              <p class="mt-1 text-[11px] text-ink-faint">
                {{ task.app_type }} · {{ task.id }} · {{ task.total_tokens }} tok
              </p>
            </button>
          </li>
        </ul>
      </div>
    </div>
  </header>
</template>
