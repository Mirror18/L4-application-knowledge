<script setup lang="ts">
import { computed } from "vue";
import { openCitation } from "../store";

const props = defineProps<{ text: string }>();

interface Block {
  type: "heading" | "code" | "list-item" | "quote" | "paragraph";
  value: string;
  level?: number;
}

interface Inline {
  type: "text" | "strong" | "code" | "citation";
  value: string;
  index?: number;
}

/** 块级 Markdown：标题、代码块、列表、引用、段落；行内：加粗、行内代码、[n] 角标。 */
const blocks = computed<Block[]>(() => {
  const source = props.text || "";
  const chunks = source.split(/```/);
  const result: Block[] = [];
  chunks.forEach((chunk, idx) => {
    if (idx % 2 === 1) {
      result.push({ type: "code", value: chunk.replace(/^\w+\n/, "").replace(/\n$/, "") });
      return;
    }
    for (const line of chunk.split("\n")) {
      const heading = /^(#{1,3})\s+(.*)$/.exec(line);
      if (heading) {
        result.push({
          type: "heading",
          level: heading[1].length,
          value: heading[2],
        });
      } else if (/^\s*[-*]\s+/.test(line)) {
        result.push({ type: "list-item", value: line.replace(/^\s*[-*]\s+/, "") });
      } else if (/^>\s?/.test(line)) {
        result.push({ type: "quote", value: line.replace(/^>\s?/, "") });
      } else if (line.trim()) {
        result.push({ type: "paragraph", value: line });
      }
    }
  });
  return result;
});

const inlinePattern = /(\*\*[^*]+\*\*|`[^`]+`|\[\d{1,3}\])/g;

function parseInline(line: string): Inline[] {
  const out: Inline[] = [];
  let last = 0;
  let match: RegExpExecArray | null;
  const pattern = new RegExp(inlinePattern.source, "g");
  while ((match = pattern.exec(line)) !== null) {
    if (match.index > last) out.push({ type: "text", value: line.slice(last, match.index) });
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      out.push({ type: "strong", value: token.slice(2, -2) });
    } else if (token.startsWith("`") && token.endsWith("`")) {
      out.push({ type: "code", value: token.slice(1, -1) });
    } else {
      out.push({ type: "citation", value: token, index: Number(token.slice(1, -1)) });
    }
    last = match.index + token.length;
  }
  if (last < line.length) out.push({ type: "text", value: line.slice(last) });
  return out;
}
</script>

<template>
  <div class="markdown-body text-sm leading-relaxed text-ink-strong">
    <template v-for="(block, bIdx) in blocks" :key="bIdx">
      <h3
        v-if="block.type === 'heading'"
        class="mb-1 mt-3 first:mt-0 text-base font-semibold text-ink-strong"
      >
        {{ block.value }}
      </h3>
      <pre v-else-if="block.type === 'code'" class="code-block my-2">{{ block.value }}</pre>
      <p v-else-if="block.type === 'list-item'" class="my-0.5 flex gap-2">
        <span class="text-brand-500">•</span>
        <span>
          <template v-for="(seg, idx) in parseInline(block.value)" :key="idx">
            <strong v-if="seg.type === 'strong'" class="font-semibold">{{ seg.value }}</strong>
            <code
              v-else-if="seg.type === 'code'"
              class="rounded bg-slate-100 px-1 font-mono text-xs"
            >{{ seg.value }}</code>
            <button
              v-else-if="seg.type === 'citation'"
              type="button"
              class="citation-badge"
              :title="`查看证据 ${seg.value}`"
              @click="openCitation(seg.index!)"
            >{{ seg.value }}</button>
            <span v-else>{{ seg.value }}</span>
          </template>
        </span>
      </p>
      <blockquote
        v-else-if="block.type === 'quote'"
        class="my-2 border-l-2 border-brand-500 pl-3 text-ink-muted"
      >
        <template v-for="(seg, idx) in parseInline(block.value)" :key="idx">
          <button
            v-if="seg.type === 'citation'"
            type="button"
            class="citation-badge"
            @click="openCitation(seg.index!)"
          >{{ seg.value }}</button>
          <span v-else>{{ seg.value }}</span>
        </template>
      </blockquote>
      <p v-else class="my-1 whitespace-pre-wrap">
        <template v-for="(seg, idx) in parseInline(block.value)" :key="idx">
          <strong v-if="seg.type === 'strong'" class="font-semibold">{{ seg.value }}</strong>
          <code
            v-else-if="seg.type === 'code'"
            class="rounded bg-slate-100 px-1 font-mono text-xs"
          >{{ seg.value }}</code>
          <button
            v-else-if="seg.type === 'citation'"
            type="button"
            class="citation-badge"
            :title="`查看证据 ${seg.value}`"
            @click="openCitation(seg.index!)"
          >{{ seg.value }}</button>
          <span v-else>{{ seg.value }}</span>
        </template>
      </p>
    </template>
  </div>
</template>
