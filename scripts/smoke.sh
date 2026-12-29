#!/usr/bin/env bash
# 端到端冒烟脚本（本地或已部署环境均可运行）
#
# 用法：
#   ./scripts/smoke.sh                      # 默认 http://127.0.0.1:8400
#   BASE_URL=http://<公网IP>:8400 ./scripts/smoke.sh
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8400}"
# CPU 推理环境下 RAG / Research / Coding 单次同步任务耗时较长，统一放宽并允许覆盖
SMOKE_LLM_TIMEOUT="${SMOKE_LLM_TIMEOUT:-1800}"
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
RAG="$(curl -fsS -m "$SMOKE_LLM_TIMEOUT" -X POST "$BASE_URL/v1/apps/rag/query" \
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
RESEARCH="$(curl -fsS -m "$SMOKE_LLM_TIMEOUT" -X POST "$BASE_URL/v1/apps/research/tasks" \
  -H 'Content-Type: application/json' \
  -d '{"topic":"检索增强生成","max_subquestions":2}')"
echo "$RESEARCH" | python3 -c "
import json,sys
t=json.load(sys.stdin)
print('status=', t['status'], 'citations=', len(t.get('citations', [])))
assert t['status']=='completed'
assert t.get('citations'), 'Research 未产生引用'
"

step "9. Coding Agent（本地仓库 → Unified Diff → 沙箱 pytest → 人工审批）"
WORK="$(mktemp -d)"
mkdir -p "$WORK/app" "$WORK/tests"
: > "$WORK/app/__init__.py"
cat > "$WORK/app/discount.py" <<'PY'
def apply_discount(price, rate):
    # BUG: 折扣计算方向写反
    return price * (1 + rate)
PY
cat > "$WORK/tests/test_discount.py" <<'PY'
from app.discount import apply_discount


def test_discount():
    assert apply_discount(100, 0.2) == 80.0
PY
CODE_SPACE="$(curl -fsS -X POST "$BASE_URL/v1/spaces" \
  -H 'Content-Type: application/json' \
  -d '{"name":"冒烟代码空间","space_type":"code_repo"}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")"
python3 - "$WORK/app/discount.py" > "$WORK/upload.json" <<'PY'
import json, pathlib, sys
print(json.dumps({"uri": "app/discount.py", "title": "discount.py",
                  "content": pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"), "kind": "code"}))
PY
curl -fsS -X POST "$BASE_URL/v1/spaces/$CODE_SPACE/documents" \
  -H 'Content-Type: application/json' --data-binary @"$WORK/upload.json" >/dev/null
python3 - "$WORK" "$CODE_SPACE" > "$WORK/coding.json" <<'PY'
import json, sys
work, space = sys.argv[1], sys.argv[2]
print(json.dumps({
    "instruction": "修复折扣方向：将 `price * (1 + rate)` 改为 `price * (1 - rate)`",
    "space_ids": [space],
    "files": ["app/discount.py"],
    "workdir": work,
    "require_approval": True,
}))
PY
curl -fsS -m "$SMOKE_LLM_TIMEOUT" -X POST "$BASE_URL/v1/apps/coding/tasks" \
  -H 'Content-Type: application/json' --data-binary @"$WORK/coding.json" > "$WORK/coding_resp.json"
python3 - "$WORK/coding_resp.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
print('coding task=', r.get('id'), 'status=', r.get('status'), 'error=', r.get('error_message'))
assert r.get('status') in ('waiting_approval', 'completed'), r.get('error_message')
assert r.get('id'), r
PY
CODING_TASK="$(python3 -c "import json,sys; print(json.load(open('$WORK/coding_resp.json'))['id'])")"
curl -fsS "$BASE_URL/v1/apps/coding/tasks/$CODING_TASK/patches" | python3 -c "
import json,sys
patches=json.load(sys.stdin)['patches']
print('patches=', [(p['file_path'], p['sandbox_status'], p['review_status']) for p in patches])
assert patches, 'Coding 未生成补丁'
assert patches[0]['sandbox_status']=='passed', patches[0].get('sandbox_output')
assert '1 - rate' in patches[0]['modified_code_snippet']
assert '1 + rate' in patches[0]['original_code_snippet']
"
curl -fsS "$BASE_URL/v1/apps/coding/tasks/$CODING_TASK/files/app/discount.py" | python3 -c "
import json,sys
d=json.load(sys.stdin)
assert '1 - rate' in d['modified']
print('preview modified ok')
"
curl -fsS -X POST "$BASE_URL/v1/apps/coding/$CODING_TASK/review" \
  -H 'Content-Type: application/json' -d '{"action":"approve","comment":"smoke ok"}' | python3 -c "
import json,sys
d=json.load(sys.stdin)
print('review=', d['status'], d['review_status'])
assert d['status']=='completed' and d['review_status']=='approved'
"
rm -rf "$WORK"

echo
echo "✅ 冒烟测试全部通过"
