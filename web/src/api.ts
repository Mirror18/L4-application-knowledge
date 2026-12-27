/** 后端 REST API 客户端与 SSE 订阅封装。 */

import type {
  AppType,
  ConnectionMode,
  DiffPatch,
  SearchHit,
  Space,
  StreamEvent,
  StreamEventName,
  SystemInfo,
  Task,
  TaskStep,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) || "";

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  const text = await response.text();
  let payload: any = null;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = text;
  }
  if (!response.ok) {
    const error = payload?.error || {};
    throw new ApiError(
      response.status,
      error.code || "http_error",
      error.message || response.statusText || "请求失败",
    );
  }
  return payload as T;
}

export const api = {
  // ---- 系统
  systemInfo: () => request<SystemInfo>("/v1/system/info"),
  downstream: () => request<Record<string, any>>("/v1/system/downstream"),

  // ---- 空间
  listSpaces: () => request<{ spaces: Space[] }>("/v1/spaces"),
  createSpace: (payload: {
    name: string;
    space_type: Space["space_type"];
    description?: string;
    tenant_id?: string;
    is_public?: boolean;
  }) => request<Space>("/v1/spaces", { method: "POST", body: JSON.stringify(payload) }),
  deleteSpace: (spaceId: string) =>
    request<{ deleted: boolean }>(`/v1/spaces/${spaceId}`, { method: "DELETE" }),
  uploadDocument: (
    spaceId: string,
    payload: { uri: string; title?: string; content: string; kind?: string },
  ) =>
    request<{ artifact_id: string; chunk_count: number; skipped: boolean }>(
      `/v1/spaces/${spaceId}/documents`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  mountDirectory: (spaceId: string, directory: string) =>
    request<{ count: number; files: { path: string }[] }>(
      `/v1/spaces/${spaceId}/mount-directory`,
      { method: "POST", body: JSON.stringify({ directory }) },
    ),
  searchSpaces: (query: string, spaceIds: string[], topK = 5) =>
    request<{ hits: SearchHit[] }>("/v1/spaces/search", {
      method: "POST",
      body: JSON.stringify({ query, space_ids: spaceIds, top_k: topK }),
    }),

  // ---- 任务
  submitTask: (payload: {
    app_type: AppType;
    title: string;
    input_params: Record<string, unknown>;
    async_mode?: boolean;
  }) => request<Task>("/v1/tasks", { method: "POST", body: JSON.stringify(payload) }),
  getTask: (taskId: string) => request<Task>(`/v1/tasks/${taskId}`),
  getTaskSteps: (taskId: string) =>
    request<{ steps: TaskStep[] }>(`/v1/tasks/${taskId}/steps`),
  listTasks: (appType?: AppType) =>
    request<{ tasks: Task[] }>(
      `/v1/tasks${appType ? `?app_type=${appType}` : ""}`,
    ),
  cancelTask: (taskId: string) =>
    request<{ status: string }>(`/v1/tasks/${taskId}/cancel`, { method: "POST" }),
  eventHistory: (taskId: string) =>
    request<{ events: StreamEvent[] }>(`/v1/tasks/${taskId}/events/history`),

  // ---- RAG
  ragQuery: (payload: {
    query: string;
    space_ids: string[];
    top_k?: number;
    tenant_id?: string;
    async_mode?: boolean;
  }) => request<{ id?: string; task_id?: string }>("/v1/apps/rag/query", {
    method: "POST",
    body: JSON.stringify(payload),
  }),

  // ---- Research
  researchTask: (payload: {
    topic: string;
    max_subquestions?: number;
    top_k?: number;
    snapshot_space_id?: string | null;
    fetch_pages?: boolean;
    async_mode?: boolean;
  }) =>
    request<{ id?: string; task_id?: string }>("/v1/apps/research/tasks", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  reportUrl: (taskId: string) => `${API_BASE}/v1/apps/research/tasks/${taskId}/report`,

  // ---- Coding
  codingTask: (payload: {
    instruction: string;
    space_ids: string[];
    files?: string[];
    workdir?: string;
    max_fix_rounds?: number;
    require_approval?: boolean;
    async_mode?: boolean;
  }) =>
    request<{ id?: string; task_id?: string }>("/v1/apps/coding/tasks", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listPatches: (taskId: string) =>
    request<{ patches: DiffPatch[] }>(`/v1/apps/coding/tasks/${taskId}/patches`),
  reviewTask: (taskId: string, action: "approve" | "reject", comment?: string) =>
    request<{ status: string; review_status: string }>(`/v1/apps/coding/${taskId}/review`, {
      method: "POST",
      body: JSON.stringify({ action, comment }),
    }),
};

export const STREAM_EVENT_NAMES: StreamEventName[] = [
  "task",
  "step",
  "evidence",
  "metrics",
  "spaces",
  "subquestions",
  "files",
  "approval",
  "approval_result",
  "done",
];

/** 订阅任务 SSE 事件流（EventSource 不可用时降级为轮询事件历史）。 */
export function subscribeTaskEvents(
  taskId: string,
  handlers: {
    onEvent: (event: StreamEvent) => void;
    onDone?: (event: StreamEvent) => void;
    onError?: (error: string) => void;
    onModeChange?: (mode: ConnectionMode) => void;
  },
): () => void {
  let closed = false;
  let source: EventSource | null = null;
  let pollTimer: number | null = null;
  let seen = 0;

  const handle = (event: StreamEvent) => {
    if (closed) return;
    handlers.onEvent(event);
    if (event.event === "done") {
      handlers.onDone?.(event);
      handlers.onModeChange?.("closed");
      cleanup();
    }
  };

  const cleanup = () => {
    closed = true;
    if (source) {
      source.close();
      source = null;
    }
    if (pollTimer !== null) {
      window.clearInterval(pollTimer);
      pollTimer = null;
    }
  };

  const startPolling = () => {
    if (closed || pollTimer !== null) return;
    handlers.onModeChange?.("polling");
    const poll = async () => {
      if (closed) return;
      try {
        const { events } = await api.eventHistory(taskId);
        for (const event of events.slice(seen)) {
          seen += 1;
          handle(event);
        }
      } catch (error) {
        handlers.onError?.(String(error));
      }
    };
    pollTimer = window.setInterval(poll, 800);
    void poll();
  };

  if (typeof EventSource === "undefined") {
    startPolling();
    return cleanup;
  }

  source = new EventSource(`${API_BASE}/v1/tasks/${taskId}/events`);
  handlers.onModeChange?.("sse");
  for (const name of STREAM_EVENT_NAMES) {
    source.addEventListener(name, (raw: MessageEvent) => {
      try {
        const data = JSON.parse(raw.data);
        handle({ event: name, data, ts: new Date().toISOString() });
      } catch (error) {
        handlers.onError?.(String(error));
      }
    });
  }
  source.onerror = () => {
    if (closed) return;
    // 连接中断：关闭 EventSource，降级轮询补齐事件（归约器幂等，历史回放安全）
    if (source) {
      source.close();
      source = null;
    }
    startPolling();
  };
  return cleanup;
}
