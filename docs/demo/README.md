# 演示视频与脚本（Demo）

## 1. 视频文件

| 文件 | 时长 | 分辨率 | 大小 | 说明 |
|---|---|---|---|---|
| [`l4-demo.mp4`](l4-demo.mp4) | 2 分 50 秒（169.8s） | 1440×900 · 24fps · H.264 | ~3.1 MB | 统一工作台端到端演示（Mock 模式，离线可复现） |

> 录制方式：Playwright Chromium 真实浏览器录屏（`recordVideo`），ffmpeg 转 H.264 MP4；
> 全程真实 UI 交互，无剪辑拼接。原始 webm 为 169.8s，转为 mp4 后时长一致。

## 2. 视频章节脚本

| 时间 | 章节 | 画面 | 讲解要点 |
|---|---|---|---|
| 0:00–0:11 | 开场标题卡 | 深色渐变标题页 | 系统定位：Kernel-Profile 统一内核 + 三大应用形态；统一内核四件事（知识空间 / 不可篡改证据池 / 任务编排 / Trace 计费） |
| 0:11–0:19 | ① 空间管理 标题卡 | 标题卡 | 三类空间 `document / code_repo / web_snapshot`；切片行号对齐 + 哈希向量；内容哈希增量跳过 |
| 0:19–0:36 | ① 空间管理 实操 | 「空间管理」Tab | 创建空间「演示空间」→ 选目标空间 → 填 URI/标题/正文 → 上传并建索引 → 右侧列表显示统计（资产/切片/证据） |
| 0:36–0:45 | ② RAG 标题卡 | 标题卡 | 空间路由 → Dense+BM25 混检 → 带引用生成 → 反幻觉校验；公共/租户空间隔离；`[1]` 角标点击滑出证据抽屉 |
| 0:45–1:09 | ② RAG 实操 | 「Multi-Space RAG」Tab | 勾选「客服知识库」→ 输入「退款多久到账」→ 提问 → 右侧步骤时间线 4 步 → 回答带 `[1]` → 成本看板实时更新 → 点击 `[1]` 打开证据抽屉（URI `docs/refund.md`、行号 L1-L2、已验证、原文快照）→ 关闭 |
| 1:09–1:18 | ③ Research 标题卡 | 标题卡 | 子问题树分解 → 网页抓取 → 证据交叉验证 → 长报告；子步骤挂 `parent_step_id`；报告结构摘要/分节/结论 |
| 1:18–1:42 | ③ Research 实操 | 「Deep Research」Tab | 输入主题「检索增强生成 RAG 技术」→ 开始研究 → 子问题树 Q1/Q2/Q3 展示 → 报告 `## 摘要 / ## 分节分析 / ## 结论与建议`、6 条引用、导出 Markdown 报告链接 → 点击 `[1]` 查看网页快照证据 |
| 1:42–1:52 | ④ Coding 标题卡 | 标题卡 | 代码检索 → 自研 unified diff → 沙箱测试（命令白名单）→ 失败回填重试 → 人工审批 approve/reject |
| 1:52–2:22 | ④ Coding 实操 | 「Coding Agent」Tab | 勾选 `discount-repo` → 输入指令「将 `price * (1 + rate)` 改为 `price * (1 - rate)`」→ 填文件 `app/discount.py` 与沙箱工作目录 → 生成补丁并验证 → 步骤：检索 → 生成补丁（第 1 轮）→ 沙箱测试（passed）→ 任务 `waiting_approval` → 展开 Diff（`- return price * (1 + rate)` / `+ return price * (1 - rate)`）→ 批准合并 → 补丁 `审批 approved`、Toast「已批准合并」 |
| 2:22–2:30 | ⑤ 收尾 | 回到 RAG 视图看成本看板 | 成本看板汇总：LLM 调用次数、Prompt/Completion/总 Tokens、USD/RMB 成本、耗时 |
| 2:30–2:50 | ⑤ 工程与验收 标题卡 | 标题卡 | 75 项测试全绿；15 条端到端评测（Mock 15/15、真实 L1 15/15）；21 条引用 100% 可追溯；Docker 单容器 8400+8080 healthy；Trace JSONL 落盘 |

## 3. 复现录制

```bash
# 1) 启动后端（Mock 模式，干净数据库）
# 清库请重建 l4 schema 后重新执行 Flyway 迁移
AICODING_LLM_MODE=mock AICODING_SEARCH_PROVIDER=local \
  AICODING_L4_DATABASE_URL="postgresql+asyncpg://aicoding:aicoding@127.0.0.1:55432/aicoding" \
  .venv/bin/python -m uvicorn app_server.api.app:app --host 127.0.0.1 --port 8400 &

# 2) 启动前端
cd web && npm run dev &

# 3) 用 Playwright 录制（脚本见 docs/demo/record_demo.mjs）
node record_demo.mjs
# 4) ffmpeg 转 mp4
ffmpeg -y -i raw/*.webm -c:v libx264 -preset medium -crf 28 -pix_fmt yuv420p \
  -movflags +faststart -vf "fps=24" docs/demo/l4-demo.mp4
```

## 4. 截图素材

| 文件 | 内容 |
|---|---|
| [`screenshots/01-home.png`](screenshots/01-home.png) | 工作台首页（Multi-Space RAG 空状态 + 模式徽章） |
| [`screenshots/02-rag-answer.png`](screenshots/02-rag-answer.png) | RAG 问答结果（4 步时间线 + 引用角标 + 成本看板） |
| [`screenshots/03-evidence-drawer.png`](screenshots/03-evidence-drawer.png) | 证据抽屉（URI / 行号 / 论断 / 原文快照） |
| [`screenshots/04-research.png`](screenshots/04-research.png) | Deep Research 报告（子问题树 + 摘要/分节/结论） |
| [`screenshots/05-coding.png`](screenshots/05-coding.png) | Coding Agent Diff 审阅与审批按钮 |
| [`screenshots/06-coding-approved.png`](screenshots/06-coding-approved.png) | 审批通过后的补丁状态（审批 approved） |
