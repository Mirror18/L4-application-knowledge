<script setup lang="ts">
import { computed } from "vue";
import { openCitation } from "../store";

const props = defineProps<{ text: string }>();

interface Segment {
  type: "text" | "citation" | "heading" | "code";
  value: string;
  index?: number;
}

/** 极简 Markdown 渲染：标题、代码块、引用角标 [n] 可点击。 */
const segments = computed<Segment[]>(() => {
  const source = props.text || "";
  const blocks = source.split(/```/);
  const result: Segment[] = [];
  blocks.forEach((block, blockIndex) => {
    if (blockIndex % 2 === 1) {
      result.push({ type: "code", value: block.replace(/^\w+\n/, "") });
      return;
    }
    const lines = block.split("\n");
    for (const line of lines) {
      if (line.startsWith("### ")) {
        result.push({ type: "heading", value: line.slice(4) });
        continue;
      }
      if (line.startsWith("## ")) {
        result.push({ type: "heading", value: line.slice(3) });
        continue;
      }
      if (line.startsWith("# ")) {
        result.push({ type: "heading", value: line.slice(2) });
        continue;
      }
      const pattern = /\[(\d{1,3})\]/g;
      let lastIndex = 0;
      let match: RegExpExecArray | null;
      while ((match = pattern.exec(line)) !== null) {
        if (match.index > lastIndex) {
          result.push({ type: "text", value: line.slice(lastIndex, match.index) });
        }
        result.push({ type: "citation", value: match[0], index: Number(match[1]) });
        lastIndex = match.index + match[0].length;
      }
      if (lastIndex < line.length) {
        result.push({ type: "text", value: line.slice(lastIndex) });
      }
      result.push({ type: "text", value: "\n" });
    }
  });
  return result;
});
</script>

<template>
  <div class="markdown-body text-sm leading-relaxed text-slate-800">
    <template v-for="(seg, idx) in segments" :key="idx">
      <h3 v-if="seg.type === 'heading'" class="mb-1 mt-3 text-base font-semibold text-slate-900">
        {{ seg.value }}
      </h3>
      <pre
        v-else-if="seg.type === 'code'"
        class="my-2 overflow-auto rounded-lg bg-slate-900 p-3 font-mono text-xs text-slate-100"
      >{{ seg.value }}</pre>
      <button
        v-else-if="seg.type === 'citation'"
        class="citation-badge"
        @click="openCitation(seg.index!)"
      >
        {{ seg.value }}
      </button>
      <span v-else class="whitespace-pre-wrap">{{ seg.value }}</span>
    </template>
  </div>
</template>
