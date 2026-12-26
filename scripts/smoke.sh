#!/usr/bin/env bash
# 端到端冒烟脚本（本地或已部署环境均可运行）
#
# 用法：
#   ./scripts/smoke.sh                      # 默认 http://127.0.0.1:8400
#   BASE_URL=http://<公网IP>:8400 ./scripts/smoke.sh
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8400}"
echo "==> 冒烟目标: $BASE_URL"

step() { echo; echo "--- $1"; }

step "1. 健康检查 GET /healthz"
HEALTH="$(curl -fsS "$BASE_URL/healthz")"
echo "$HEALTH"
echo "$HEALTH" | grep -q '"status":"ok"'

step "2. 运行时信息 GET /v1/system/info"
INFO="$(curl -fsS "$BASE_URL/v1/system/info")"
echo "$INFO" | python3 -c "import json,sys; d=json.load(sys.stdin); print('llm_mode=', d['llm_mode'], 'search=', d['search_provider'], 'model=', d['default_model'])"

step "3. 创建知识空间"
SPACE_ID="$(curl -fsS -X POST "$BASE_URL/v1/spaces" \
  -H 'Content-Type: application/json' \
  -d '{"name":"冒烟测试空间","space_type":"document","description":"冒烟测试用","is_public":true}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")"
echo "space_id=$SPACE_ID"

step "4. 导入文档"
curl -fsS -X POST "$BASE_URL/v1/spaces/$SPACE_ID/documents" \
  -H 'Content-Type: application/json' \
  -d '{"uri":"docs/smoke.md","title":"冒烟文档","content":"# 冒烟文档\n退货政策：签收后 7 天内可无理由退货。退款 3 个工作日到账。"}'
echo

step "5. RAG 问答（带引用）"
RAG="$(curl -fsS -X POST "$BASE_URL/v1/apps/rag/query" \
  -H 'Content-Type: application/json' \
  -d "{\"query\":\"退货期限是多久\",\"space_ids\":[\"$SPACE_ID\"]}")"
echo "$RAG" | python3 -c "
import json,sys
d=json.load(sys.stdin)
print('status=', d['status'])
print('answer=', (d['answer'] or '')[:120])
print('citations=', len(d['citations']))
print('usage=', d['usage'])
assert d['status']=='completed', 'RAG 任务未完成'
assert d['citations'], 'RAG 未产生引用'
assert d['citations'][0]['evidence']['uri']=='docs/smoke.md', '引用来源不匹配'
"

step "6. 任务列表与步骤"
TASK_ID="$(echo "$RAG" | python3 -c "import json,sys; print(json.load(sys.stdin)['task_id'])")"
curl -fsS "$BASE_URL/v1/tasks/$TASK_ID/steps" | python3 -c "
import json,sys
steps=json.load(sys.stdin)['steps']
print('steps=', [s['step_name'] for s in steps])
assert len(steps) >= 3
"

step "7. SSE 事件历史"
curl -fsS "$BASE_URL/v1/tasks/$TASK_ID/events/history" | python3 -c "
import json,sys
events=json.load(sys.stdin)['events']
names=[e['event'] for e in events]
print('events=', names)
assert 'step' in names and 'done' in names
"

step "8. Deep Research（本地快照）"
WEB_SPACE="$(curl -fsS -X POST "$BASE_URL/v1/spaces" \
  -H 'Content-Type: application/json' \
  -d '{"name":"冒烟快照空间","space_type":"web_snapshot","is_public":true}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")"
curl -fsS -X POST "$BASE_URL/v1/spaces/$WEB_SPACE/documents" \
  -H 'Content-Type: application/json' \
  -d '{"uri":"https://example.org/smoke","title":"冒烟网页","kind":"web","content":"检索增强生成通过外部知识检索提升大模型回答准确性。"}' >/dev/null
RESEARCH="$(curl -fsS -X POST "$BASE_URL/v1/apps/research/tasks" \
  -H 'Content-Type: application/json' \
  -d '{"topic":"检索增强生成","max_subquestions":2}')"
echo "$RESEARCH" | python3 -c "
import json,sys
t=json.load(sys.stdin)
print('status=', t['status'], 'citations=', len(t.get('citations', [])))
assert t['status']=='completed'
assert t.get('citations'), 'Research 未产生引用'
"

echo
echo "✅ 冒烟测试全部通过"
