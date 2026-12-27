/** 全局响应式状态与唯一任务事件归约器（TaskController）。 */

import { computed, reactive } from "vue";
import { api, subscribeTaskEvents } from "./api";
import type {
  AppType,
  Citation,
  ConnectionMode,
  EvidenceItem,
  Space,
  StreamEvent,
  SystemInfo,
  TabKey,
  Task,
  TaskSession,
  TaskStatus,
  ToastMessage,
  UsageMetrics,
} from "./types";

export const APP_TYPES: AppType[] = ["research", "coding", "rag"];

function emptyMetrics(): UsageMetrics {
  return {
    llm_calls: 0,
    input_tokens: 0,
    output_tokens: 0,
    total_tokens: 0,
    total_cost_usd: 0,
  };
}

function emptySession(appType: AppType): TaskSession {
  return {
    appType,
    taskId: null,
    task: null,
    steps: [],
    patches: [],
    subquestions: [],
    files: [],
    routedSpaces: [],
    loading: false,
    connection: "idle",
    error: null,
    reviewBusy: false,
  };
}

interface AppStore {
  ui: { activeTab: TabKey; recentTasksOpen: boolean };
  systemInfo: SystemInfo | null;
  downstream: Record<string, any> | null;
  spaces: Space[];
  spacesLoading: boolean;
  sessions: Record<AppType, TaskSession>;
  metrics: {
    current: UsageMetrics;
    cumulative: UsageMetrics;
    sessionBaseline: UsageMetrics;
  };
  drawer: { open: boolean; activeIndex: number | null; citations: Citation[] };
  recentTasks: Task[];
  toast: ToastMessage | null;
}

export const store = reactive<AppStore>({
  ui: { activeTab: "rag", recentTasksOpen: false },
  systemInfo: null,
  downstream: null,
  spaces: [],
  spacesLoading: false,
  sessions: {
    research: emptySession("research"),
    coding: emptySession("coding"),
    rag: emptySession("rag"),
  },
  metrics: {
    current: emptyMetrics(),
    cumulative: emptyMetrics(),
    sessionBaseline: emptyMetrics(),
  },
  drawer: { open: false, activeIndex: null, citations: [] },
  recentTasks: [],
  toast: null,
});

let toastTimer: number | null = null;

export function notify(
  message: string,
  tone: ToastMessage["tone"] = "info",
  duration = 3200,
) {
  store.toast = { message, tone };
  if (toastTimer !== null) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    if (store.toast?.message === message) store.toast = null;
  }, duration);
}

/** 当前激活 Tab 对应的任务会话（空间管理时回退到 rag）。 */
export const activeSession = computed<TaskSession>(() => {
  const key: AppType =
    store.ui.activeTab === "spaces" ? "rag" : (store.ui.activeTab as AppType);
  return store.sessions[key];
});

export const activeCitation = computed(
  () =>
    store.drawer.citations.find((c) => c.citation_index === store.drawer.activeIndex) ||
    null,
);

export const costRmb = computed(
  () =>
    store.metrics.current.total_cost_usd *
    Number(store.systemInfo?.usd_to_rmb_rate ?? 7.2),
);

export const cumulativeRmb = computed(
  () =>
    store.metrics.cumulative.total_cost_usd *
    Number(store.systemInfo?.usd_to_rmb_rate ?? 7.2),
);

/** URL ?tab= 与 Tab 状态双向同步（不引入 router）。 */
export function setActiveTab(tab: TabKey, syncUrl = true) {
  store.ui.activeTab = tab;
  store.ui.recentTasksOpen = false;
  if (syncUrl) {
    const url = new URL(window.location.href);
    url.searchParams.set("tab", tab);
    window.history.replaceState({}, "", url.toString());
  }
}

export function initTabFromUrl() {
  const tab = new URL(window.location.href).searchParams.get("tab") as TabKey | null;
  if (tab && [...APP_TYPES, "spaces"].includes(tab)) {
    setActiveTab(tab, false);
  }
}

export async function refreshSpaces() {
  store.spacesLoading = true;
  try {
    const { spaces } = await api.listSpaces();
    store.spaces = spaces;
  } catch (error) {
    notify(`加载空间失败: ${error}`, "error");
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
  try {
    store.downstream = await api.downstream();
  } catch {
    store.downstream = null;
  }
}

export async function loadRecentTasks() {
  try {
    const { tasks } = await api.listTasks();
    store.recentTasks = tasks;
  } catch (error) {
    notify(`加载任务历史失败: ${error}`, "error");
  }
}

function sumMetrics(list: UsageMetrics[]): UsageMetrics {
  return list.reduce<UsageMetrics>(
    (acc, item) => ({
      llm_calls: acc.llm_calls + item.llm_calls,
      input_tokens: acc.input_tokens + item.input_tokens,
      output_tokens: acc.output_tokens + item.output_tokens,
      total_tokens: acc.total_tokens + item.total_tokens,
      total_cost_usd: acc.total_cost_usd + item.total_cost_usd,
      latency_ms: item.latency_ms ?? acc.latency_ms,
    }),
    emptyMetrics(),
  );
}

function refreshCumulative() {
  store.metrics.cumulative = sumMetrics([
    store.metrics.sessionBaseline,
    store.metrics.current,
  ]);
}

/** 新任务启动时：把上一任务的 current 记入基线，当前指标归零。 */
function beginTaskMetrics() {
  store.metrics.sessionBaseline = sumMetrics([
    store.metrics.sessionBaseline,
    store.metrics.current,
  ]);
  store.metrics.current = emptyMetrics();
  refreshCumulative();
}

function applyMetricsSnapshot(data: Record<string, any>) {
  store.metrics.current = {
    llm_calls: Number(data.llm_calls ?? store.metrics.current.llm_calls),
    input_tokens: Number(data.input_tokens ?? store.metrics.current.input_tokens),
    output_tokens: Number(data.output_tokens ?? store.metrics.current.output_tokens),
    total_tokens: Number(data.total_tokens ?? store.metrics.current.total_tokens),
    total_cost_usd: Number(data.total_cost_usd ?? store.metrics.current.total_cost_usd),
    latency_ms: Number(data.latency_ms ?? store.metrics.current.latency_ms ?? 0),
  };
  refreshCumulative();
}

function upsertStep(session: TaskSession, data: Record<string, any>) {
  const id = String(data.step_id || "");
  if (!id) return;
  const next: TaskSession["steps"][number] = {
    task_id: String(data.task_id || session.taskId || ""),
    step_id: id,
    parent_step_id: data.parent_step_id ?? null,
    step_index: Number(data.step_index ?? 0),
    step_name: String(data.step_name || ""),
    step_type: String(data.step_type || ""),
    status: data.status || "pending",
    input_payload: data.input_payload || {},
    output_payload: data.output_payload || {},
    tokens_used: Number(data.tokens_used ?? 0),
    cost_usd: Number(data.cost_usd ?? 0),
    latency_ms: Number(data.latency_ms ?? 0),
  };
  const idx = session.steps.findIndex((s) => s.step_id === id);
  if (idx >= 0) session.steps[idx] = next;
  else session.steps.push(next);
  session.steps.sort((a, b) => a.step_index - b.step_index);
}

function upsertCitation(data: Record<string, any>) {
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
    task_id: String(data.task_id || activeSession.value.taskId || ""),
    evidence_id: evidence.id,
    citation_index: index,
    is_verified: data.is_verified !== false,
    evidence,
  });
  store.drawer.citations.sort((a, b) => a.citation_index - b.citation_index);
}

function upsertPatches(session: TaskSession, data: Record<string, any>) {
  const incoming = (data.patches as any[] | undefined) || [];
  for (const patch of incoming) {
    const idx = session.patches.findIndex((p) => p.id === patch.id);
    if (idx >= 0) session.patches[idx] = { ...session.patches[idx], ...patch };
    else session.patches.push(patch);
  }
}

function hydrateTask(task: Task) {
  const session = store.sessions[task.app_type];
  session.task = task;
  session.taskId = task.id;
  if (task.citations?.length) {
    store.drawer.citations = task.citations;
  }
}

const TERMINAL: TaskStatus[] = ["completed", "failed", "cancelled"];

/** 会话级订阅句柄：同一应用新任务会替换旧订阅，不同应用互不影响。 */
const subscriptions = new Map<AppType, () => void>();

function stopSubscription(appType: AppType) {
  subscriptions.get(appType)?.();
  subscriptions.delete(appType);
}

async function hydrateTaskDetails(appType: AppType, taskId: string) {
  const session = store.sessions[appType];
  try {
    const task = await api.getTask(taskId);
    if (session.taskId !== taskId) return;
    hydrateTask(task);
    applyMetricsSnapshot({
      llm_calls: store.metrics.current.llm_calls,
      input_tokens: task.input_tokens,
      output_tokens: task.output_tokens,
      total_tokens: task.total_tokens,
      total_cost_usd: task.total_cost_usd,
      latency_ms: task.latency_ms,
    });
    const [stepsResult, patchesResult] = await Promise.all([
      api.getTaskSteps(taskId),
      task.app_type === "coding"
        ? api.listPatches(taskId)
        : Promise.resolve({ patches: [] }),
    ]);
    if (session.taskId !== taskId) return;
    for (const step of stepsResult.steps) upsertStep(session, step);
    session.patches = patchesResult.patches;
    if (TERMINAL.includes(task.status)) {
      session.loading = false;
      if (task.status === "failed") {
        session.error = task.error_message || "任务执行失败";
        notify(`任务失败: ${session.error}`, "error");
      }
      void loadRecentTasks();
    }
  } catch (error) {
    notify(`刷新任务失败: ${error}`, "error");
  }
}

/** 幂等 SSE 事件归约：重复事件与降级回放不产生重复数据。 */
export function reduceEvent(appType: AppType, event: StreamEvent) {
  const session = store.sessions[appType];
  const data = event.data || {};
  session.taskId = String(data.task_id || session.taskId || "");

  switch (event.event) {
    case "task": {
      if (session.task) {
        session.task = { ...session.task, status: data.status || session.task.status };
      }
      if (data.status === "waiting_approval" || TERMINAL.includes(data.status)) {
        session.loading = false;
        void hydrateTaskDetails(appType, session.taskId!);
      }
      break;
    }
    case "step":
      upsertStep(session, data);
      break;
    case "spaces":
      session.routedSpaces = Array.isArray(data.selected) ? data.selected : [];
      break;
    case "subquestions":
      session.subquestions = Array.isArray(data.sub_questions) ? data.sub_questions : [];
      break;
    case "files":
      session.files = Array.isArray(data.files) ? data.files : [];
      break;
    case "evidence":
      upsertCitation(data);
      break;
    case "metrics":
      applyMetricsSnapshot(data);
      break;
    case "approval":
      upsertPatches(session, data);
      session.loading = false;
      void hydrateTaskDetails(appType, session.taskId!);
      break;
    case "approval_result":
      session.loading = false;
      void hydrateTaskDetails(appType, session.taskId!);
      break;
    case "done":
      session.loading = false;
      session.connection = "closed";
      void hydrateTaskDetails(appType, session.taskId!);
      break;
  }
}

/** 挂载 SSE 订阅（借助后端历史回放补齐中途连接的进度）。 */
export function attachSubscription(appType: AppType, taskId: string) {
  stopSubscription(appType);
  const session = store.sessions[appType];
  session.connection = "idle";
  const unsubscribe = subscribeTaskEvents(taskId, {
    onEvent: (event) => reduceEvent(appType, event),
    onDone: () => {
      session.loading = false;
    },
    onModeChange: (mode: ConnectionMode) => {
      session.connection = mode;
    },
    onError: (message) => {
      session.error = message;
      notify(`事件流错误: ${message}`, "warning");
    },
  });
  subscriptions.set(appType, unsubscribe);
}

/** 统一任务启动入口：视图只传提交函数，运行时管道由 store 管理。 */
export async function startTask(
  appType: AppType,
  submit: () => Promise<{ id?: string; task_id?: string }>,
) {
  const session = store.sessions[appType];
  stopSubscription(appType);
  beginTaskMetrics();
  Object.assign(session, emptySession(appType), { loading: true, connection: "idle" });
  store.drawer = { open: false, activeIndex: null, citations: [] };
  try {
    const accepted = await submit();
    const taskId = accepted.id || accepted.task_id;
    if (!taskId) throw new Error("未返回 task_id");
    session.taskId = taskId;
    attachSubscription(appType, taskId);
  } catch (error) {
    session.loading = false;
    session.error = String(error);
    notify(`提交失败: ${error}`, "error");
  }
}

/** 从任务历史载入任务：终态直接水合，活跃任务重新挂载 SSE。 */
export async function loadTask(taskId: string) {
  try {
    const task = await api.getTask(taskId);
    const session = store.sessions[task.app_type];
    stopSubscription(task.app_type);
    beginTaskMetrics();
    Object.assign(session, emptySession(task.app_type), { taskId: task.id, task });
    store.drawer = { open: false, activeIndex: null, citations: [] };
    hydrateTask(task);
    applyMetricsSnapshot({
      llm_calls: 0,
      input_tokens: task.input_tokens,
      output_tokens: task.output_tokens,
      total_tokens: task.total_tokens,
      total_cost_usd: task.total_cost_usd,
      latency_ms: task.latency_ms,
    });
    await hydrateTaskDetails(task.app_type, task.id);
    setActiveTab(task.app_type);
    if (!TERMINAL.includes(task.status)) {
      session.loading = true;
      attachSubscription(task.app_type, task.id);
    }
    store.ui.recentTasksOpen = false;
  } catch (error) {
    notify(`加载任务失败: ${error}`, "error");
  }
}

export async function cancelCurrentTask(appType: AppType) {
  const taskId = store.sessions[appType].taskId;
  if (!taskId) return;
  try {
    await api.cancelTask(taskId);
    notify("任务已取消", "info");
    stopSubscription(appType);
    await hydrateTaskDetails(appType, taskId);
  } catch (error) {
    notify(`取消失败: ${error}`, "error");
  }
}

export async function reviewPatch(
  taskId: string,
  action: "approve" | "reject",
  comment: string,
) {
  const session = store.sessions.coding;
  session.reviewBusy = true;
  try {
    await api.reviewTask(taskId, action, comment);
    notify(action === "approve" ? "已批准合并" : "已拒绝补丁", "success");
    await hydrateTaskDetails("coding", taskId);
  } catch (error) {
    notify(`审批失败: ${error}`, "error");
  } finally {
    session.reviewBusy = false;
  }
}

export function openCitation(index: number) {
  store.drawer.open = true;
  store.drawer.activeIndex = index;
}

export function shiftCitation(delta: number) {
  const list = store.drawer.citations;
  if (!list.length) return;
  const current = list.findIndex((c) => c.citation_index === store.drawer.activeIndex);
  const next = (current + delta + list.length) % list.length;
  openCitation(list[next].citation_index);
}

export function closeDrawer() {
  store.drawer.open = false;
}
