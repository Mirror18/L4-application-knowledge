"""Unified Diff 生成、解析与应用（不依赖 git 二进制）。"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class DiffHunk:
    """一个 diff 区块。"""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[str] = field(default_factory=list)

    def header(self) -> str:
        return (
            f"@@ -{self.old_start},{self.old_count} "
            f"+{self.new_start},{self.new_count} @@"
        )

    def render(self) -> str:
        return "\n".join([self.header(), *self.lines])


@dataclass
class ParsedDiff:
    """解析后的 unified diff。"""

    old_path: str
    new_path: str
    hunks: list[DiffHunk] = field(default_factory=list)

    @property
    def additions(self) -> int:
        return sum(1 for h in self.hunks for l in h.lines if l.startswith("+"))

    @property
    def deletions(self) -> int:
        return sum(1 for h in self.hunks for l in h.lines if l.startswith("-"))


def make_unified_diff(
    original: str,
    modified: str,
    *,
    file_path: str,
    context_lines: int = 3,
) -> str:
    """生成标准 unified diff（`--- a/path` / `+++ b/path` 头）。"""
    old_lines = original.splitlines()
    new_lines = modified.splitlines()
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{file_path}",
            tofile=f"b/{file_path}",
            lineterm="",
            n=context_lines,
        )
    )
    if not diff_lines:
        return ""
    return "\n".join(diff_lines) + "\n"


def parse_unified_diff(text: str) -> ParsedDiff:
    """解析 unified diff 文本为结构化对象；非法输入抛 `ValueError`。"""
    if not text or not text.strip():
        raise ValueError("diff 文本为空")
    lines = text.splitlines()
    old_path = ""
    new_path = ""
    hunks: list[DiffHunk] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("--- "):
            old_path = line[4:].strip()
        elif line.startswith("+++ "):
            new_path = line[4:].strip()
        elif line.startswith("@@"):
            header = line[2:].strip()
            parts = header.split("@@")[0].strip().split()
            if len(parts) < 2:
                raise ValueError(f"非法 hunk 头: {line}")
            old_range = parts[0].lstrip("-").split(",")
            new_range = parts[1].lstrip("+").split(",")
            hunk = DiffHunk(
                old_start=int(old_range[0]),
                old_count=int(old_range[1]) if len(old_range) > 1 else 1,
                new_start=int(new_range[0]),
                new_count=int(new_range[1]) if len(new_range) > 1 else 1,
            )
            index += 1
            while index < len(lines) and not lines[index].startswith("@@"):
                if lines[index].startswith(("--- ", "+++ ")):
                    break
                hunk.lines.append(lines[index])
                index += 1
            hunks.append(hunk)
            continue
        index += 1
    if not hunks:
        raise ValueError("diff 中没有 hunk")
    return ParsedDiff(old_path=old_path, new_path=new_path, hunks=hunks)


def apply_unified_diff(original: str, diff_text: str) -> str:
    """把 unified diff 应用到原始文本，返回修改后的内容。

    按 hunk 头部的行号定位原始行并替换；上下文行必须匹配，否则抛 `ValueError`。
    """
    parsed = parse_unified_diff(diff_text)
    original_lines = original.splitlines()
    result: list[str] = []
    cursor = 0  # 已复制到 result 的原始行数（0-based）
    for hunk in parsed.hunks:
        start_index = max(0, hunk.old_start - 1)
        if start_index < cursor:
            raise ValueError("hunk 重叠或顺序错误")
        result.extend(original_lines[cursor:start_index])
        cursor = start_index
        for line in hunk.lines:
            if not line:
                continue
            tag, content = line[0], line[1:]
            if tag == " ":
                if cursor >= len(original_lines) or original_lines[cursor] != content:
                    raise ValueError(f"上下文不匹配（行 {cursor + 1}）: {content!r}")
                result.append(original_lines[cursor])
                cursor += 1
            elif tag == "-":
                if cursor >= len(original_lines) or original_lines[cursor] != content:
                    raise ValueError(f"删除行不匹配（行 {cursor + 1}）: {content!r}")
                cursor += 1
            elif tag == "+":
                result.append(content)
            elif tag == "\\":  # "\ No newline at end of file"
                continue
            else:
                raise ValueError(f"非法 diff 行前缀: {line[:1]!r}")
    result.extend(original_lines[cursor:])
    return "\n".join(result) + ("\n" if original.endswith("\n") or result else "")


def write_file_safely(root: Path, relative_path: str, content: str) -> Path:
    """在 `root` 沙箱目录内写入文件，拒绝越界路径（`..` / 绝对路径 / 前缀绕过）。"""
    root_resolved = Path(root).resolve()
    candidate = Path(relative_path)
    if candidate.is_absolute():
        raise ValueError(f"拒绝写入绝对路径: {relative_path}")
    target = (root_resolved / candidate).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"路径越界，拒绝写入: {relative_path}") from exc
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


__all__ = [
    "DiffHunk",
    "ParsedDiff",
    "make_unified_diff",
    "parse_unified_diff",
    "apply_unified_diff",
    "write_file_safely",
]
