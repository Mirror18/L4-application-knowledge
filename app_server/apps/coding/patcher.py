"""Coding Agent 的代码检索与补丁生成（Plan → Patch）。"""

from __future__ import annotations

from typing import Any

from app_server.apps.base import parse_json_object
from app_server.apps.coding.diff_utils import make_unified_diff
from app_server.core.orchestrator.runtime import Runtime

PATCH_SYSTEM_PROMPT = (
    "你是严谨的代码修改助手。请基于给出的文件当前内容与修改要求，输出修改后的完整文件内容。\n"
    "硬性要求：\n"
    "1. 只输出一个 JSON 对象，格式为 {\"new_content\": \"修改后的完整文件内容\"}；\n"
    "2. 不要输出 Markdown 代码围栏、解释或额外字段；\n"
    "3. 尽量保持原有代码风格与无关代码不变；\n"
    "4. 若无需修改，new_content 与当前内容相同。"
)

PATCH_USER_TEMPLATE = """[[CODING_PATCH]]
文件路径：{file_path}
修改要求：{instruction}

CURRENT_FILE:
{current_content}
FILE_END"""


def build_patch_messages(file_path: str, current_content: str, instruction: str) -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": PATCH_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": PATCH_USER_TEMPLATE.format(
                file_path=file_path,
                instruction=instruction,
                current_content=current_content,
            ),
        },
    ]


class PatchGenerator:
    """让 LLM 产出修改后的文件内容并生成 unified diff。"""

    async def generate(
        self,
        runtime: Runtime,
        *,
        file_path: str,
        current_content: str,
        instruction: str,
    ) -> dict[str, Any]:
        messages = build_patch_messages(file_path, current_content, instruction)
        result = await runtime.llm_chat(
            messages, temperature=0.1, max_tokens=2000, step_name="generate_patch"
        )
        parsed = parse_json_object(result.content)
        new_content = parsed.get("new_content")
        if not isinstance(new_content, str):
            # 兜底：把输出当作完整文件内容（容忍模型不按 JSON 输出）
            new_content = result.content
        new_content = new_content.strip("\n")
        original = current_content.strip("\n")
        unified_diff = make_unified_diff(original, new_content, file_path=file_path)
        return {
            "file_path": file_path,
            "original_content": original,
            "new_content": new_content,
            "unified_diff": unified_diff,
            "changed": bool(unified_diff),
        }


__all__ = ["PatchGenerator", "PATCH_SYSTEM_PROMPT", "PATCH_USER_TEMPLATE", "build_patch_messages"]
