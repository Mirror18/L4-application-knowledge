<script setup lang="ts">
import { onMounted, ref } from "vue";
import CostMetrics from "./components/CostMetrics.vue";
import EvidenceDrawer from "./components/EvidenceDrawer.vue";
import CodingView from "./views/CodingView.vue";
import RagView from "./views/RagView.vue";
import ResearchView from "./views/ResearchView.vue";
import SpacesView from "./views/SpacesView.vue";
import { loadSystemInfo, store } from "./store";

type Tab = "research" | "coding" | "rag" | "spaces";

const activeTab = ref<Tab>("rag");

const tabs: { key: Tab; label: string; hint: string }[] = [
  { key: "research", label: "Deep Research", hint: "子问题树 · 抓取 · 长报告" },
  { key: "coding", label: "Coding Agent", hint: "Diff · 沙箱测试 · 审批" },
  { key: "rag", label: "Multi-Space RAG", hint: "多空间 · 混检 · 引用问答" },
  { key: "spaces", label: "空间管理", hint: "导入文档 · 挂载代码" },
];

onMounted(() => {
  void loadSystemInfo();
});
</script>

<template>
  <div class="min-h-screen bg-slate-50 pb-16">
    <header class="border-b border-slate-200 bg-white">
      <div class="mx-auto max-w-7xl px-4 py-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 class="text-xl font-bold text-slate-900">
              AICoding L4 · 统一应用工作台
            </h1>
            <p class="text-xs text-slate-500">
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
          </div>
        </div>

        <nav class="mt-4 flex flex-wrap gap-2">
          <button
            v-for="tab in tabs"
            :key="tab.key"
            class="rounded-lg px-3 py-2 text-left text-sm transition"
            :class="activeTab === tab.key ? 'bg-indigo-600 text-white shadow' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'"
            @click="activeTab = tab.key"
          >
            <span class="block font-medium">{{ tab.label }}</span>
            <span
              class="block text-[11px]"
              :class="activeTab === tab.key ? 'text-indigo-100' : 'text-slate-400'"
            >
              {{ tab.hint }}
            </span>
          </button>
        </nav>
      </div>
    </header>

    <main class="mx-auto max-w-7xl px-4 py-5">
      <div class="mb-4">
        <CostMetrics />
      </div>

      <ResearchView v-if="activeTab === 'research'" />
      <CodingView v-else-if="activeTab === 'coding'" />
      <RagView v-else-if="activeTab === 'rag'" />
      <SpacesView v-else />
    </main>

    <EvidenceDrawer />

    <div
      v-if="store.toast"
      class="fixed bottom-5 left-1/2 z-50 -translate-x-1/2 rounded-lg bg-slate-900 px-4 py-2 text-sm text-white shadow-lg"
    >
      {{ store.toast }}
    </div>
  </div>
</template>
