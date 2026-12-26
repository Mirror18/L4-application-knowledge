"""文档 / 代码切片：按行对齐、带重叠、保留行号范围。"""

from __future__ import annotations

from dataclasses import dataclass

from app_server.core.spaces.text import count_tokens


@dataclass
class ChunkDraft:
    """待入库的切片草稿。"""

    chunk_index: int
    content: str
    token_count: int
    line_start: int
    line_end: int


def _split_long_line(line: str, size: int) -> list[str]:
    """单行超长（如压缩后的 JSON / minified 代码）时按字符窗口切分。"""
    return [line[i : i + size] for i in range(0, len(line), size)] or [line]


def chunk_text(
    text: str,
    *,
    size: int = 800,
    overlap: int = 100,
) -> list[ChunkDraft]:
    """把文本按字符窗口切分为切片，尽量对齐行边界并保留行号。

    - ``size``：单切片目标最大字符数；
    - ``overlap``：相邻切片重叠字符数（保证跨边界语义连续）；
    - 返回值带 1-based 的 ``line_start`` / ``line_end``。
    """
    if not text or not text.strip():
        return []
    size = max(50, size)
    overlap = max(0, min(overlap, size // 2))

    # 预处理：超长行拆分为伪行，保持行号映射
    lines = text.splitlines()
    if not lines:
        lines = [text]
    normalised: list[tuple[str, int]] = []
    for line_no, line in enumerate(lines, start=1):
        if len(line) <= size:
            normalised.append((line, line_no))
        else:
            for piece in _split_long_line(line, size):
                normalised.append((piece, line_no))

    drafts: list[ChunkDraft] = []
    buffer: list[str] = []
    buffer_len = 0
    start_line = normalised[0][1]
    end_line = normalised[0][1]
    index = 0

    def flush() -> None:
        nonlocal buffer, buffer_len, start_line, end_line, index
        if not buffer:
            return
        content = "\n".join(buffer).strip("\n")
        if content:
            drafts.append(
                ChunkDraft(
                    chunk_index=index,
                    content=content,
                    token_count=count_tokens(content),
                    line_start=start_line,
                    line_end=end_line,
                )
            )
            index += 1
        # 生成重叠尾巴
        if overlap > 0:
            tail: list[str] = []
            tail_len = 0
            for prev in reversed(buffer):
                if tail_len + len(prev) + 1 > overlap:
                    break
                tail.insert(0, prev)
                tail_len += len(prev) + 1
            buffer = tail
            buffer_len = tail_len
        else:
            buffer = []
            buffer_len = 0

    for content, line_no in normalised:
        if buffer and buffer_len + len(content) + 1 > size:
            flush()
            if buffer:
                # 重叠后仍需续写，起始行号取尾巴首行对应的行号
                start_line = line_no
            else:
                start_line = line_no
        elif not buffer:
            start_line = line_no
        buffer.append(content)
        buffer_len += len(content) + 1
        end_line = line_no

    if buffer:
        content = "\n".join(buffer).strip("\n")
        if content:
            drafts.append(
                ChunkDraft(
                    chunk_index=index,
                    content=content,
                    token_count=count_tokens(content),
                    line_start=start_line,
                    line_end=end_line,
                )
            )
    return drafts
