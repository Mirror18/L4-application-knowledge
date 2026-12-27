<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, watch } from "vue";
import { activeCitation, closeDrawer, openCitation, shiftCitation, store } from "../store";

const citations = computed(() => store.drawer.citations);
const active = computed(() => activeCitation.value);
const evidence = computed(() => active.value?.evidence || null);

const sourceLabel: Record<string, string> = {
  web_url: "网页快照",
  code_file: "代码文件",
  doc_chunk: "文档切片",
};

function lineLabel(lineStart?: number | null, lineEnd?: number | null) {
  if (!lineStart) return "";
  return lineEnd && lineEnd !== lineStart ? `L${lineStart}-L${lineEnd}` : `L${lineStart}`;
}

function onKeydown(event: KeyboardEvent) {
  if (!store.drawer.open) return;
  if (event.key === "Escape") closeDrawer();
  else if (event.key === "ArrowLeft") shiftCitation(-1);
  else if (event.key === "ArrowRight") shiftCitation(1);
}

watch(
  () => store.drawer.open,
  (open) => {
    document.body.style.overflow = open ? "hidden" : "";
  },
);

onMounted(() => window.addEventListener("keydown", onKeydown));
onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
  document.body.style.overflow = "";
});
</script>

<template>
  <div>
    <div
      v-if="store.drawer.open"
      class="fixed inset-0 z-30 bg-slate-900/30"
      @click="closeDrawer"
    />
    <aside
      v-show="store.drawer.open"
      role="dialog"
      aria-modal="true"
      aria-label="证据抽屉"
      class="fixed right-0 top-0 z-40 flex h-full w-full max-w-xl transform flex-col overflow-y-auto border-l border-slate-200 bg-white shadow-2xl transition-transform duration-200"
      :class="store.drawer.open ? 'translate-x-0' : 'translate-x-full'"
    >
      <header class="sticky top-0 flex items-center justify-between border-b border-slate-200 bg-white px-5 py-3">
        <div>
          <h3 class="text-base font-semibold text-ink-strong">证据抽屉</h3>
          <p class="text-xs text-ink-muted">
            共 {{ citations.length }} 条证据 · 原文快照不可篡改 · ←/→ 切换 · Esc 关闭
          </p>
        </div>
        <button class="btn-secondary" @click="closeDrawer">关闭</button>
      </header>

      <div class="flex flex-wrap items-center gap-1.5 border-b border-slate-100 px-5 py-3">
        <button
          v-for="c in citations"
          :key="c.citation_index"
          class="badge border"
          :class="[
            c.citation_index === store.drawer.activeIndex
              ? 'border-brand-600 bg-brand-600 text-white'
              : c.is_verified
                ? 'border-slate-200 bg-slate-100 text-slate-700 hover:bg-slate-200'
                : 'border-amber-300 bg-amber-50 text-amber-700',
          ]"
          @click="openCitation(c.citation_index)"
        >
          [{{ c.citation_index }}]
          <span v-if="!c.is_verified" class="ml-1">未验证</span>
        </button>
        <span v-if="citations.length === 0" class="text-sm text-ink-faint">暂无证据</span>
      </div>

      <div v-if="active && evidence" class="space-y-4 px-5 py-4">
        <div class="flex flex-wrap items-center gap-2">
          <span class="badge bg-brand-100 text-brand-700">[{{ active.citation_index }}]</span>
          <span class="badge bg-slate-100 text-slate-600">
            {{ sourceLabel[evidence.source_type] || evidence.source_type }}
          </span>
          <span
            class="badge"
            :class="active.is_verified ? 'bg-emerald-100 text-emerald-700' : 'bg-amber-100 text-amber-700'"
          >
            {{ active.is_verified ? "已验证" : "未验证" }}
          </span>
          <span class="text-xs text-ink-faint">置信度 {{ evidence.confidence.toFixed(2) }}</span>
        </div>

        <div>
          <p class="label">来源 URI</p>
          <a
            v-if="evidence.source_type === 'web_url'"
            :href="evidence.uri"
            target="_blank"
            rel="noreferrer"
            class="break-all text-sm text-brand-600 hover:underline"
          >
            {{ evidence.uri }}
          </a>
          <p v-else class="break-all font-mono text-sm text-ink-strong">{{ evidence.uri }}</p>
        </div>

        <div class="grid grid-cols-2 gap-3 text-sm">
          <div>
            <p class="label">标题</p>
            <p class="text-ink-strong">{{ evidence.title }}</p>
          </div>
          <div>
            <p class="label">行号 / 切片</p>
            <p class="font-mono text-ink-strong">
              {{ lineLabel(evidence.line_start, evidence.line_end) || evidence.chunk_id || "—" }}
            </p>
          </div>
        </div>

        <div v-if="active.claim_text">
          <p class="label">对应论断</p>
          <p class="panel text-sm text-ink-strong">{{ active.claim_text }}</p>
        </div>

        <div>
          <p class="label">原文快照（不可篡改）</p>
          <pre class="code-block max-h-96 whitespace-pre-wrap">{{ evidence.snippet }}</pre>
        </div>
      </div>

      <div v-else-if="active" class="px-5 py-4 text-sm text-amber-700">
        该引用没有对应的证据记录（已被反幻觉校验标记）。
      </div>
      <div v-else class="px-5 py-4 text-sm text-ink-muted">
        点击报告/回答中的 <span class="citation-badge">[1]</span> 角标即可查看对应原文快照。
      </div>
    </aside>
  </div>
</template>
