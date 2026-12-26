import { chromium } from '/home/mirror/.npm/_npx/bbb8a2c4738e2b0c/node_modules/playwright/index.mjs';
import fs from 'node:fs';

const VIDEO_DIR = '/tmp/l4demo/raw2';
fs.rmSync(VIDEO_DIR, { recursive: true, force: true });
fs.mkdirSync(VIDEO_DIR, { recursive: true });

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  recordVideo: { dir: VIDEO_DIR, size: { width: 1440, height: 900 } },
});
const page = await context.newPage();
const pause = (ms) => page.waitForTimeout(ms);

const API = 'http://127.0.0.1:8400';
async function post(path, body) {
  const res = await fetch(API + path, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
  return res.json();
}

// ---- 准备演示数据
const docSpace = await post('/v1/spaces', { name: '客服知识库', space_type: 'document', description: '退款 售后 常见问题', is_public: true });
await post(`/v1/spaces/${docSpace.id}/documents`, { uri: 'docs/refund.md', title: '退款政策',
  content: '# 退款政策\n用户在下单后 7 天内可以申请无理由退款。退款将在 3 个工作日内原路返回。\n\n# 发票说明\n电子发票将在订单完成后 24 小时内发送到预留邮箱。' });
const webSpace = await post('/v1/spaces', { name: '网络快照库', space_type: 'web_snapshot', description: '网页快照', is_public: true });
await post(`/v1/spaces/${webSpace.id}/documents`, { uri: 'https://example.org/rag', title: 'RAG 技术综述', kind: 'web',
  content: '检索增强生成（RAG）通过外部知识检索提升大模型回答准确性。常见流程包括切片、向量化、检索与重排。' });
await post(`/v1/spaces/${webSpace.id}/documents`, { uri: 'https://example.org/hybrid', title: '混合检索实践', kind: 'web',
  content: '混合检索同时使用稠密向量与 BM25 稀疏检索，常用 RRF 融合排序。' });

const repoSpace = await post('/v1/spaces', { name: 'discount-repo', space_type: 'code_repo', description: '折扣计算示例仓库' });
const proj = '/tmp/l4demo/proj';
fs.rmSync(proj, { recursive: true, force: true });
fs.mkdirSync(`${proj}/app`, { recursive: true });
fs.mkdirSync(`${proj}/tests`, { recursive: true });
const src = 'def apply_discount(price, rate):\n    # BUG: 折扣方向写反\n    return price * (1 + rate)\n';
fs.writeFileSync(`${proj}/app/discount.py`, src);
fs.writeFileSync(`${proj}/tests/test_discount.py`, 'from app.discount import apply_discount\n\n\ndef test_discount():\n    assert apply_discount(100, 0.2) == 80.0\n');
await post(`/v1/spaces/${repoSpace.id}/documents`, { uri: 'app/discount.py', kind: 'code', content: src });

// ---- 章节标题卡
function cardHtml(title, subtitle, bullets) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    body{margin:0;height:100vh;display:flex;flex-direction:column;justify-content:center;align-items:center;
      background:linear-gradient(135deg,#0f172a 0%,#1e293b 55%,#312e81 100%);color:#e2e8f0;
      font-family:"Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif;}
    h1{font-size:64px;margin:0 0 16px;letter-spacing:2px;color:#fff}
    .sub{font-size:26px;color:#93c5fd;margin-bottom:44px}
    ul{font-size:24px;line-height:2.0;color:#cbd5e1;list-style:none;padding:0}
    li::before{content:"▸ ";color:#6366f1}
    .brand{position:fixed;bottom:36px;left:48px;font-size:18px;color:#64748b}
    .num{position:fixed;top:36px;right:48px;font-size:22px;color:#475569}
  </style></head><body>
    <h1>${title}</h1><div class="sub">${subtitle}</div>
    <ul>${bullets.map(b => `<li>${b}</li>`).join('')}</ul>
    <div class="brand">AICoding L4 · 应用与知识层</div><div class="num">${subtitle}</div>
  </body></html>`;
}

async function showCard(html, ms) {
  await page.setContent(html);
  await pause(ms);
}

// ---- 0. 开场标题
await showCard(cardHtml('AICoding L4 统一应用工作台',
  'Kernel-Profile 架构 · 三大应用形态',
  ['Deep Research Agent — 子问题树 · 抓取 · 带引用长报告',
   'Coding Agent — Unified Diff · 沙箱测试闭环 · 人工审批',
   'Multi-Space RAG — 空间路由 · Dense+BM25 混检 · 证据抽屉',
   '统一内核：知识空间 · 不可篡改证据池 · 任务编排 · Trace 计费']), 11000);

// ---- 1. 空间管理
await showCard(cardHtml('① 空间管理', '统一知识空间抽象',
  ['三类空间：document / code_repo / web_snapshot',
   '文档导入：切片 + 行号对齐 + 向量化（哈希向量）',
   '代码目录挂载：批量导入仓库文件',
   '内容哈希增量：相同内容自动跳过重建']), 8000);

await page.goto('http://127.0.0.1:8080/', { waitUntil: 'networkidle' });
await pause(2500);
await page.locator('nav button:has-text("空间管理")').click();
await pause(3000);
await page.locator('input[placeholder="例如：客服知识库"]').fill('演示空间');
await pause(1500);
await page.locator('button:has-text("创建空间")').click();
await pause(2500);
await page.locator('select').nth(1).selectOption(docSpace.id);
await page.locator('input[placeholder="docs/refund.md 或 https://..."]').fill('docs/faq.md');
await pause(1200);
await page.locator('input[placeholder="退款政策"]').fill('常见问题');
await page.locator('textarea[placeholder="粘贴文档内容…"]').fill('# 常见问题\n如何重置密码？在设置页面点击「重置密码」，系统会发送验证邮件。');
await pause(2000);
await page.locator('button:has-text("上传文档并建索引")').click();
await pause(3500);

// ---- 2. RAG
await showCard(cardHtml('② Multi-Space RAG 助手', '空间路由 → 混合检索 → 带引用生成 → 反幻觉校验',
  ['语义路由：公共空间 + 租户私有空间隔离',
   'Dense（哈希向量）+ BM25 双路归一化融合',
   '回答带 [1] 角标，点击滑出证据抽屉查看原文快照',
   'Verifier 二阶校验：编造角标自动标记 [未验证]']), 9000);

await page.goto('http://127.0.0.1:8080/', { waitUntil: 'networkidle' });
await pause(1500);
await page.locator('nav button:has-text("Multi-Space RAG")').click();
await pause(2500);
await page.locator('label:has-text("客服知识库") input[type=checkbox]').first().check();
await pause(1500);
await page.locator('input[placeholder*="退款多久到账"]').fill('退款多久到账');
await pause(2000);
await page.locator('button:has-text("提问")').click();
await page.waitForSelector('button.citation-badge', { timeout: 20000 });
await pause(8000);
await page.locator('button.citation-badge').first().click();
await pause(11000);
await page.locator('button:has-text("关闭")').click();
await pause(2500);

// ---- 3. Deep Research
await showCard(cardHtml('③ Deep Research Agent', '子问题树分解 → 抓取 → 证据交叉验证 → 长篇报告',
  ['LLM 规划 3-5 个子问题（解析失败有确定性兜底）',
   'WebSearcher：本地快照空间 / DuckDuckGo 联网 + HTML 正文提取',
   '子步骤挂 parent_step_id 形成子问题树',
   '报告结构：摘要 / 分节分析 / 结论与建议，支持导出 Markdown']), 9000);

await page.goto('http://127.0.0.1:8080/', { waitUntil: 'networkidle' });
await pause(1500);
await page.locator('nav button:has-text("Deep Research")').click();
await pause(2500);
await page.locator('input[placeholder*="检索增强生成"]').fill('检索增强生成 RAG 技术');
await pause(2000);
await page.locator('button:has-text("开始研究")').click();
await page.waitForSelector('h3:has-text("摘要")', { timeout: 25000 });
await pause(9000);
await page.locator('button.citation-badge').first().click();
await pause(9000);
await page.locator('button:has-text("关闭")').click();
await pause(2000);

// ---- 4. Coding
await showCard(cardHtml('④ Coding Agent', '代码检索 → Unified Diff → 沙箱测试反馈闭环 → 人工审批',
  ['代码空间检索定位 + 显式 files 参数',
   '自研 unified diff 生成/解析/应用（不依赖 git 二进制）',
   'LocalSandbox（命令白名单 + 超时）或 L2 Agent 沙箱',
   '沙箱失败 → 报错回填 → 重试修正（最多 max_fix_rounds 轮）',
   'approve → completed / reject → cancelled']), 10000);

await page.goto('http://127.0.0.1:8080/', { waitUntil: 'networkidle' });
await pause(1500);
await page.locator('nav button:has-text("Coding Agent")').click();
await pause(2500);
await page.locator('label:has-text("discount-repo") input[type=checkbox]').first().check();
await page.locator('textarea').fill('修复折扣方向：将 `price * (1 + rate)` 改为 `price * (1 - rate)`');
await pause(1500);
await page.locator('input[placeholder="app/discount.py"]').fill('app/discount.py');
await page.locator('input[placeholder="/path/to/repo"]').fill(proj);
await pause(2000);
await page.locator('button:has-text("生成补丁并验证")').click();
await page.waitForSelector('button:has-text("批准合并")', { timeout: 25000 });
await pause(3000);
await page.locator('button:has-text("展开 Diff")').click();
await pause(10000);
await page.locator('button:has-text("批准合并")').click();
await pause(5000);

// ---- 5. 收尾：成本看板 + 总结
await page.locator('nav button:has-text("Multi-Space RAG")').click();
await pause(6000);

await showCard(cardHtml('⑤ 工程与验收', 'Kernel-Profile · 可测试 · 可部署',
  ['75 项单元/集成测试全绿（存储/空间/证据/编排/三大 Profile/API）',
   '15 条端到端场景评测：Mock 15/15，真实 L1(qwen3-0.6b) 15/15',
   '21 条引用 100% 可追溯（snippet == chunks.content 三重校验）',
   'Docker 多阶段构建：单容器 8400(API) + 8080(Web)，健康检查 healthy',
   '全链路 X-Trace-Id 透传，Trace JSONL 落盘 $AICODING_TRACE_DIR']), 14000);

await context.close();
await browser.close();

const files = fs.readdirSync(VIDEO_DIR).filter(f => f.endsWith('.webm'));
console.log('VIDEO:', files.map(f => `${VIDEO_DIR}/${f}`).join('\n'));
