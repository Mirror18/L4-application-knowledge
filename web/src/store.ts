/** 全局应用状态（Composable）：空间列表、当前任务、证据抽屉与成本看板。 */

import { computed, reactive } from "vue";
import { api } from "./api";
import type { Citation, EvidenceItem, Space, Task, UsageMetrics } from "./types";

interface DrawerState {
  open: boolean;
  activeIndex: number | null;
  citations: Citation[];
}

interface AppStore {
  spaces: Space[];
  spacesLoading: boolean;
  systemInfo: Record<string, any> | null;
  task: Task | null;
  metrics: UsageMetrics;
  drawer: DrawerState;
  toast: string | null;
}

export const store = reactive<AppStore>({
  spaces: [],
  spacesLoading: false,
  systemInfo: null,
  task: null,
  metrics: {
    llm_calls: 0,
    input_tokens: 0,
    output_tokens: 0,
    total_tokens: 0,
    total_cost_usd: 0,
  },
  drawer: { open: false, activeIndex: null, citations: [] },
  toast: null,
});

export function notify(message: string, duration = 3200) {
  store.toast = message;
  window.setTimeout(() => {
    if (store.toast === message) store.toast = null;
  }, duration);
}

export async function refreshSpaces() {
  store.spacesLoading = true;
  try {
    const { spaces } = await api.listSpaces();
    store.spaces = spaces;
  } catch (error) {
    notify(`加载空间失败: ${error}`);
  } finally {
    store.spacesLoading = false;
  }
}

export async function loadSystemInfo() {
  try {
    store.systemInfo = await api.systemInfo();
  } catch {
    store.systemInfo = null;
  }
}

export function resetTask() {
  store.task = null;
  store.metrics = {
    llm_calls: 0,
    input_tokens: 0,
    output_tokens: 0,
    total_tokens: 0,
    total_cost_usd: 0,
  };
  store.drawer = { open: false, activeIndex: null, citations: [] };
}

export function setTask(task: Task | null) {
  store.task = task;
  if (task) {
    store.metrics = {
      llm_calls: store.metrics.llm_calls,
      input_tokens: task.input_tokens,
      output_tokens: task.output_tokens,
      total_tokens: task.total_tokens,
      total_cost_usd: task.total_cost_usd,
      latency_ms: task.latency_ms,
    };
    store.drawer.citations = task.citations || [];
  }
}

export function applyMetrics(data: Record<string, any>) {
  store.metrics = {
    llm_calls: Number(data.llm_calls ?? store.metrics.llm_calls),
    input_tokens: Number(data.input_tokens ?? store.metrics.input_tokens),
    output_tokens: Number(data.output_tokens ?? store.metrics.output_tokens),
    total_tokens: Number(data.total_tokens ?? store.metrics.total_tokens),
    total_cost_usd: Number(data.total_cost_usd ?? store.metrics.total_cost_usd),
    latency_ms: Number(data.latency_ms ?? store.metrics.latency_ms ?? 0),
  };
}

export function addEvidenceEvent(data: Record<string, any>) {
  const index = Number(data.citation_index ?? 0);
  const evidence = data.evidence as EvidenceItem | undefined;
  if (!index || !evidence) return;
  const existing = store.drawer.citations.find((c) => c.citation_index === index);
  if (existing) {
    existing.evidence = evidence;
    existing.evidence_id = evidence.id;
    return;
  }
  store.drawer.citations.push({
    id: `live-${index}`,
    task_id: store.task?.id || "",
    evidence_id: evidence.id,
    citation_index: index,
    is_verified: true,
    evidence,
  });
  store.drawer.citations.sort((a, b) => a.citation_index - b.citation_index);
}

export function openCitation(index: number) {
  store.drawer.open = true;
  store.drawer.activeIndex = index;
}

export function closeDrawer() {
  store.drawer.open = false;
}

export const activeCitation = computed(() =>
  store.drawer.citations.find((c) => c.citation_index === store.drawer.activeIndex) || null,
);

export const costRmb = computed(
  () =>
    store.metrics.total_cost_usd *
    Number(store.systemInfo?.usd_to_rmb_rate ?? 7.2),
);
