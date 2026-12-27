# L4 前端设计架构（Frontend Design Architecture）

> 本文解释 **统一应用工作台 Web UI（`web/`）** 的信息架构、设计系统、状态/事件架构与组件边界，
> 是 `ARCHITECTURE.md` §1 前端方框与 `BOUNDARY.md` 第 3 条「统一前端工作台」的展开设计。
> 技术栈事实与接口契约见 `../reference/rest-api.md`、`../reference/sse-protocol.md`；
> 阶段实现记录见 `../phase-reports/P3.2-Vue3统一工作台.md`。

---

## 1. 设计定位与范围

L4 前端不是三个彼此独立的页面，而是**一个围绕「任务」组织的证据工作台**：

- 三大应用（Deep Research / Coding Agent / Multi-Space RAG）的输入形态不同，但后端都是
  `POST 提交任务 → SSE 推送事件 → 产出带引用的结果`，因此前端也应当共享同一条**任务运行时管道**；
- 「证据抽屉」「成本看板」「步骤时间线」是跨应用的一等公民，不隶属于某个视图；
- 前端不持有业务真相：任务状态、证据原文、Token/成本全部来自 `:8400`，本地状态只做**投影与缓存**。

### 1.1 设计目标

| 目标 | 含义 |
|---|---|
| 单一运行时 | SSE 订阅、断线降级、状态还原、任务取消只实现一次，视图不重复编排 |
| 证据优先 | 任何模型输出中的 `[n]` 角标都可一键回溯不可篡改原文快照 |
| 可观测 | 实时展示步骤进度、连接模式（SSE/轮询）、Token/USD/RMB 成本与 Trace |
| 跨视图连续 | 切换 Tab 不丢失运行中任务的进度，历史任务可回看与重新订阅 |
| 零新增运行时依赖 | 保持 Vue 3 + Vite + TailwindCSS；不引入状态库、UI 库、Markdown 库、Router |

### 1.2 兼容性硬约束

为保持 `docs/demo/record_demo.mjs` 录屏脚本与既有验收流程可复现，重构必须保留以下 DOM 锚点：

- `nav button` 的四个标签文案：`Deep Research` / `Coding Agent` / `Multi-Space RAG` / `空间管理`；
- 关键 `placeholder` 与按钮文案（如「提问」「开始研究」「生成补丁并验证」「批准合并」「展开 Diff」「关闭」）；
- 可点击引用角标使用 `button.citation-badge`；Research 报告一级小节使用 `h3`（如「摘要」）；
- RAG 空间勾选保留 `label:has-text("客服知识库") input[type=checkbox]` 结构与 SpacesView 前两个 `select` 的顺序。

---

## 2. 信息架构与布局

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  AppHeader  品牌 · 运行模式徽章 · 下游可达性 · 连接状态 · 任务历史入口          │
├──────────────────────────────────────────────────────────────────────────────┤
│  TabNav     Deep Research │ Coding Agent │ Multi-Space RAG │ 空间管理         │
├──────────────────────────────────────────────────────────────────────────────┤
│  CostStrip  [本次任务] Prompt/Completion/Tokens/USD¥/耗时 · [会话累计] · 重置  │
├───────────────────────────────────────────┬──────────────────────────────────┤
│                                           │                                  │
│  Primary Canvas（2/3）                    │  Context Rail（1/3）             │
│   ┌ 输入区（表单 / 参数 / 空间勾选）       │   ┌ StepTimeline 执行步骤树       │
│   └ TaskResultCard（状态/错误/输出/操作）  │   │   进度汇总 + 步骤输出详情      │
│      ├ Research: 子问题树 + Markdown 报告  │   ├ 应用专属说明 / 检索来源       │
│      ├ Coding:   Markdown + DiffViewer     │   └ （可选）引用清单              │
│      └ RAG:      Markdown 回答 + 引用角标  │                                  │
│                                           │                                  │
├───────────────────────────────────────────┴──────────────────────────────────┤
│  Global Overlays: EvidenceDrawer（右侧抽屉） · Toast · RecentTasks（弹层）     │
└──────────────────────────────────────────────────────────────────────────────┘
```

**导航策略**：Tab 状态放在 `store.ui.activeTab`，与 URL `?tab=<key>` 双向同步
（`history.replaceState`，刷新后仍停留在原视图）；不引入 vue-router，避免为 4 个视图增加一个依赖与路由配置层。

**布局策略**：`max-w-7xl` 单列容器 + `lg:grid-cols-3` 主副双栏；窄屏自动堆叠为单列，
抽屉改为全宽。输入区与结果区同屏，避免「提交后滚到别处」的认知断层。

---

## 3. 视觉设计系统

### 3.1 设计令牌

在 `tailwind.config.js` 的 `theme.extend` 中定义语义色，样式类收敛到 `style.css` 的 `@layer components`：

| 令牌 | 值 | 语义用途 |
|---|---|---|
| `brand.50 / 500 / 600 / 700` | `eef2ff / 6366f1 / 4f46e5 / 4338ca` | 主操作、激活 Tab、引用角标 |
| `surface.canvas / surface.card` | `f8fafc / ffffff` | 页面底色、卡片底 |
| `ink.strong / ink.muted / ink.faint` | `0f172a / 64748b / 94a3b8` | 主文本、辅助文本、元信息 |
| `status.success / warning / danger / info` | `emerald / amber / rose / sky` | 任务与步骤状态、验证结果、沙箱结果 |
| `code.bg / code.fg` | `0f172a / e2e8f0` | 证据快照、Diff、代码块 |

字体沿用系统无衬线栈 + 代码区 `ui-monospace`；中文优先 `PingFang SC / Microsoft YaHei`。
圆角统一 `rounded-lg`（控件/卡片内元素）与 `rounded-xl`（卡片/看板）；阴影仅 `shadow-sm` 与抽屉 `shadow-2xl` 两级。

### 3.2 状态语义（跨组件统一）

| 状态 | 配色 | 文案 | 适用对象 |
|---|---|---|---|
| `pending` / `idle` | slate | 等待中 / 暂无 | 任务、步骤、补丁 |
| `running` | sky | 执行中 | 任务、步骤，配脉冲指示点 |
| `waiting_approval` | amber | 待人工审批 | 任务、步骤、补丁 |
| `completed` / `passed` / `approved` | emerald | 已完成 / 通过 / 已批准 | 任务、步骤、沙箱、审批 |
| `failed` / `rejected` | rose | 失败 / 已拒绝 | 任务、步骤、沙箱、审批 |
| `cancelled` / `skipped` | slate | 已取消 / 已跳过 | 任务、沙箱 |

统一由 `TaskStatusBadge.vue` 渲染，禁止各视图各自硬编码状态配色，避免语义漂移。

### 3.3 基础组件约定

- **按钮**：`.btn-primary` / `.btn-secondary` / `.btn-danger` / `.btn-ghost`（幽灵按钮用于卡片内次要操作）；
  所有按钮在 `disabled` 时统一半透明 + `cursor-not-allowed`；
- **表单**：`.input` 统一边框与 focus ring；`.label` 统一小号大写辅助标签；
- **卡片**：`.card` 是唯一主容器；`.panel` 用于次级分区（如步骤项、输入区）；
- **空状态**：`.empty-state` 提供「图标 + 一句话引导 + 可选动作」，禁止裸显示「暂无」；
- **引用角标**：`button.citation-badge` 可聚焦、可点击，带 `title` 提示「查看证据 [n]」。

---

## 4. 状态与数据流架构

### 4.1 单向数据流

```
用户交互 ──▶ api.ts（REST / SSE）
                 │  StreamEvent / Task / Space
                 ▼
        TaskController（唯一事件归约器 + 订阅生命周期管理）
                 │  幂等 upsert
                 ▼
        store（单一响应式真相源，分 slice）
                 │  只读投影
                 ▼
        Views / Components（无本地业务真相）
```

**核心原则**：视图里不出现 `subscribeTaskEvents`、`EventSource`、`getTaskSteps`、
`listPatches` 的调用；视图只调用 store 提供的动作（`startTask` / `reviewTask` / `loadTask` / `cancelTask`）。

### 4.2 Store 分层

```
store = reactive({
  ui:       { activeTab, recentTasksOpen },
  system:   SystemInfo | null, downstream: Record<string, unknown> | null,
  spaces:   Space[], spacesLoading,
  sessions: Record<AppType, TaskSession>,   // 按应用隔离，切 Tab 不串台
  metrics:  { current: UsageMetrics, cumulative: UsageMetrics, sessionBaseline: UsageMetrics },
  drawer:   { open, activeIndex, citations: Citation[] },
  recentTasks: Task[],
  toast:    { message, tone } | null,
})
```

`TaskSession` 结构：

```ts
interface TaskSession {
  appType: AppType;
  taskId: string | null;
  task: Task | null;
  steps: TaskStep[];
  patches: DiffPatch[];
  subquestions: string[];
  files: string[];
  routedSpaces: string[];
  loading: boolean;
  connection: "idle" | "sse" | "polling" | "closed";
  error: string | null;
  reviewBusy: boolean;
}
```

**为什么按 `AppType` 分会话**：旧实现用全局 `store.task` 承载三个视图的结果，
在 RAG 提问后切到 Coding 会看到 RAG 的回答；分会话后每个应用有独立任务上下文，
同时共享同一份成本看板与证据抽屉（由当前激活视图的 session 决定抽屉内容）。

### 4.3 SSE 事件归约表（幂等）

`TaskController` 对 10 类事件执行**幂等 upsert**，因此 SSE 断线后轮询回放、历史回放
或重复事件都不会产生重复行：

| 事件 | 归约动作 | 是否触发 HTTP 补充拉取 |
|---|---|---|
| `task` | 更新 `session.task.status`；终态或 `waiting_approval` 时结束 `loading` | 是（终态/挂起时 `hydrateTask`） |
| `step` | 按 `step_id` upsert 到 `session.steps` | 否 |
| `spaces` | 设置 `session.routedSpaces` | 否 |
| `subquestions` | 设置 `session.subquestions` | 否 |
| `files` | 设置 `session.files` | 否 |
| `evidence` | 按 `citation_index` upsert 到 `drawer.citations` | 否 |
| `metrics` | 更新 `metrics.current`；按「任务起始基线 + 当前增量」更新 `metrics.cumulative` | 否 |
| `approval` | 按 `patch.id` upsert 到 `session.patches`；结束 `loading` | 是（`hydrateTask` 补全 `sandbox_output`） |
| `approval_result` | 结束 `loading` | 是（`hydrateTask`） |
| `done` | 结束 `loading`、标记 `connection=closed` | 是（`hydrateTask` 拉终态详情 + 刷新任务历史） |

**指标口径**：`metrics` 事件携带的是**单任务累计值**，不是增量。
因此 `metrics.current = 事件快照`，`metrics.cumulative = sessionBaseline + current`；
新任务开始时把上一任务的 `current` 记入 `sessionBaseline`，避免重复累加，也避免
「换任务时 `llm_calls` 残留而 token 归零」的口径不一致。

### 4.4 订阅生命周期与降级

- `TaskController` 按 `appType` 维护 `Map<AppType, Unsubscribe>`：同一应用提交新任务时先关闭旧订阅；
  不同应用可并行持有各自订阅，**切换 Tab 不会中断后台任务**；
- `EventSource` 收到 `done` 后自动关闭；`waiting_approval` 时流按后端设计保持打开，
  前端通过 `approval` / `task(waiting_approval)` 结束 loading，审批后由 `approval_result` + `done` 收尾；
- `EventSource.onerror` 或环境不支持时降级为 `/events/history` 800ms 轮询，`connection` 切为 `polling`，
  用 `seen` 游标取增量；由于归约器幂等，降级瞬间重放历史不会造成数据重复；
- 任务失败/取消或用户主动取消时关闭订阅，错误写入 `session.error` 并以 Toast 提示一次；
- `cancelTask(taskId)` 在 `running` / `waiting_approval` 状态可用，调用后刷新终态。

---

## 5. 组件架构

```
App.vue
├─ AppHeader.vue            品牌、系统模式徽章、下游可达性、连接指示、任务历史开关
├─ TabNav.vue               四 Tab 导航 + URL ?tab= 同步
├─ CostMetrics.vue          本次任务 / 会话累计成本与 Token 看板
├─ RecentTasks.vue          最近任务弹层（api.listTasks → loadTask）
├─ views/
│  ├─ RagView.vue           ← TaskResultCard + StepTimeline
│  ├─ ResearchView.vue      ← TaskResultCard + StepTimeline（子问题树）
│  ├─ CodingView.vue        ← TaskResultCard + DiffViewer + StepTimeline
│  └─ SpacesView.vue        ← 空间 CRUD / 文档导入 / 目录挂载 / 混合检索验证
├─ components/
│  ├─ TaskResultCard.vue    状态徽章 / trace / 取消 / 错误条 / Markdown 输出 / 导出链接
│  ├─ TaskStatusBadge.vue   统一状态语义
│  ├─ StepTimeline.vue      按 parent_step_id 还原任意深度子步骤树 + 可展开输出
│  ├─ MarkdownView.vue      块级 Markdown + 行内格式 + 可点击 [n] 角标
│  ├─ DiffViewer.vue        变更统计 + 折叠预览 + unified diff + 沙箱输出 + 审批
│  ├─ EvidenceDrawer.vue    角标切换 / 上下条 / Esc 关闭 / 原文快照 / 校验状态
│  └─ Toast.vue             带语义配色的全局提示
└─ store.ts + api.ts + types.ts
```

| 模块 | 职责 | 关键输入 → 输出 |
|---|---|---|
| `api.ts` | REST 客户端、`ApiError` 映射、`subscribeTaskEvents` 双模订阅 | `TaskSession` 动作 → `Task` / `StreamEvent` |
| `store.ts` | 响应式切片 + `TaskController` 归约器 + 业务动作 | `StreamEvent` → 幂等状态更新 |
| `types.ts` | 与后端 Pydantic Schema 对齐的强类型，消除 `any` | 编译期契约校验 |
| `TaskResultCard.vue` | 统一结果外壳：状态、Trace、错误、取消、Markdown | `session: TaskSession` → 用户操作事件 |
| `StepTimeline.vue` | 树形还原 + 进度汇总（`已完成/总数`）+ 输出明细 | `steps: TaskStep[]` → 只读展示 |
| `MarkdownView.vue` | 标题/列表/引用/代码块/加粗/行内代码 + `[n]` 按钮 | `text: string` → `openCitation(n)` |
| `DiffViewer.vue` | 补丁列表、+/- 统计、折叠态预览、沙箱日志、审批意见 | `patches, busy` → `review` 事件 |
| `EvidenceDrawer.vue` | 证据索引切换、键盘导航、不可篡改快照展示 | `drawer` → `openCitation/closeDrawer` |

### 5.1 关键交互约定

1. **Diff 折叠态也有信息量**：折叠时展示 `+n / -m` 变更统计与最多 4 行变更预览，
   点击「展开 Diff」查看完整 unified diff；兼容演示脚本的展开动作；
2. **证据抽屉**：打开时锁定 body 滚动、支持 `Esc` 关闭与 `[←]/[→]` 切换角标，
   展示 URI、行号/切片、论断原文、置信度、验证状态与原文快照；
3. **步骤时间线**：`parent_step_id` 递归展平支持任意层级，显示进度计数，
   点击步骤行可展开完整 `output_payload`（不再截断丢失信息）；
4. **任务历史**：弹层列出最近任务（按创建时间倒序），点击后切到对应 Tab 并
   `loadTask`：终态任务直接水合，运行/挂起任务重新挂载 SSE（借助后端历史回放补齐进度）。

---

## 6. 与后端契约的映射

| 前端动作 | 后端端点 | 说明 |
|---|---|---|
| 加载运行模式 | `GET /v1/system/info`、`/v1/system/downstream` | 下游探测非阻塞，失败仅展示「不可用」 |
| 空间管理 | `/v1/spaces*` | 列表、创建、删除、导入文档、挂载目录 |
| 检索验证 | `POST /v1/spaces/search` | 空间管理内可视化验证 Dense+BM25 命中 |
| 提交任务 | `/v1/apps/{rag,research,coding}/tasks` | 统一 `async_mode=true` |
| 实时进度 | `GET /v1/tasks/{id}/events` + `/events/history` | SSE 主通道 + 轮询降级 |
| 水合详情 | `GET /v1/tasks/{id}`、`/steps`、`/apps/coding/tasks/{id}/patches` | `hydrateTask` 一次拉齐 |
| 任务历史/取消 | `GET /v1/tasks`、`POST /v1/tasks/{id}/cancel` | 历史回看与主动终止 |
| 人工审批 | `POST /v1/apps/coding/{id}/review` | approve / reject |

错误统一经 `ApiError` 映射为 `code + message`：表单/参数错误用 Toast，
任务级失败写入 `session.error` 并在结果卡片展示错误条（含 `error_message`）。

---

## 7. 可访问性与响应式

- 所有交互元素使用语义标签（`<button>` / `<label>` / `<nav>` / `<aside>`），可键盘聚焦；
- 抽屉提供 `role="dialog"`、`aria-modal="true"`、关闭按钮与 `Esc`；
- 状态不只靠颜色区分，始终配文字标签；
- `lg` 以上双栏，`lg` 以下主副栏堆叠；成本看板、Tab 导航、空间标签均允许换行；
- 代码/Diff/证据快照使用等宽字体并限制最大高度、内部滚动。

---

## 8. MVP 边界（明确不做）

- 不引入 vue-router、Pinia、组件库、Markdown 解析器与图表库：当前 4 视图 + 10 类事件用原生组合式 API 足够；
- 不做登录/多租户切换界面（后端租户隔离已具备，UI 暂只暴露默认租户）；
- 不做 SSE 事件持久化到 localStorage 或离线队列；
- 不做可拖拽布局、多窗口分屏与暗色主题切换（令牌已预留语义色，后续可低成本接入）。

---

## 9. 验收清单

| 维度 | 验收标准 |
|---|---|
| 类型与构建 | `npm run build`（`vue-tsc --noEmit` + `vite build`）通过，无 `any` 逃逸到视图层 |
| 功能回归 | `docs/demo/record_demo.mjs` 的 DOM 锚点全部可用，四场景交互无 console error |
| 状态隔离 | 连续在 RAG / Research / Coding 提交任务，切换 Tab 结果不串台、后台任务继续更新 |
| 幂等性 | 强制触发 SSE 断线降级轮询后，步骤、证据、补丁条数不翻倍 |
| 成本口径 | 新任务开始时 `current` 归零、`cumulative` 正确累加，不残留上一任务 `llm_calls` |
| 审批闭环 | `waiting_approval` 时按钮恢复可提交；approve/reject 后结果与补丁状态同步终态 |
| 证据溯源 | 点击 `[n]` 打开抽屉，URI / 行号 / 论断 / 原文快照一致，`Esc` 可关闭 |
| 文档一致性 | 本文与 `ARCHITECTURE.md`、`docs/README.md`、`P3.2` 阶段报告互相引用、无冲突 |
