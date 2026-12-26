"""文本基础工具：token 计数与中英文混合分词（供 BM25 与哈希向量共用）。"""

from __future__ import annotations

import re

_ASCII_WORD_RE = re.compile(r"[a-zA-Z0-9_]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_STOPWORDS = {
    "the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are",
    "was", "were", "be", "by", "with", "as", "at", "from", "that", "this", "it",
    "的", "了", "和", "是", "在", "我", "有", "就", "不", "人", "都", "一", "与",
}


def tokenize(text: str) -> list[str]:
    """中英文混合分词：ASCII 单词小写化 + 中文单字与相邻二元组。"""
    tokens: list[str] = []
    lowered = text.lower()
    for word in _ASCII_WORD_RE.findall(lowered):
        if word not in _STOPWORDS and len(word) > 1:
            tokens.append(word)
    cjk_chars = _CJK_RE.findall(text)
    for char in cjk_chars:
        if char not in _STOPWORDS:
            tokens.append(char)
    for i in range(len(cjk_chars) - 1):
        tokens.append(cjk_chars[i] + cjk_chars[i + 1])
    return tokens


def count_tokens(text: str) -> int:
    """轻量 token 计数估算：中文按字、英文按 4 字符 1 token。"""
    if not text:
        return 0
    cjk = len(_CJK_RE.findall(text))
    other = len(text) - cjk
    return max(1, cjk + (other + 3) // 4)
