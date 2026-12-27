"""文本清洗工具：保证写入 PostgreSQL 的文本不含 NUL 字节。

PostgreSQL 的 text/varchar 列不接受 ``0x00``（报错
``invalid byte sequence for encoding "UTF8": 0x00``）。网页抓取或二进制文档
解码后可能夹带 NUL，因此在抓取提取与落库边界统一清洗。
"""

from __future__ import annotations


def sanitize_text(value: str) -> str:
    """移除 NUL 字符，其余内容原样保留。"""
    if not value or "\x00" not in value:
        return value
    return value.replace("\x00", "")


__all__ = ["sanitize_text"]
